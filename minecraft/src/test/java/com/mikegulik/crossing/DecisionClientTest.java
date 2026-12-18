package com.mikegulik.crossing;

import static com.mikegulik.crossing.DecisionClient.*;
import static org.junit.jupiter.api.Assertions.*;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class DecisionClientTest {
    private final UUID world = UUID.randomUUID();
    private final Observation request = new Observation(world, "norm", 57, -5, 3, 0, List.of("survey", "explore"), 300,
            new Project("depot-haystack", "wheat", 4, 4, 9, 64));
    private final String reply = """
            {"actor":"norm","world":"%s","version":57,"choice":"survey","source":"foundry",
             "reason":"selected","decisionId":"norm:57"}
            """.formatted(world);

    @Test void rejectsMismatchedOrMalformedRepliesAndCommands() {
        assertEquals(new Selection("survey", "foundry"), request.selection(reply));
        assertEquals(new Selection("survey", "rules"), request.selection(reply.replace("foundry", "rules")));
        for (String invalid : List.of(reply.replace("norm", "mei"), reply.replace("norm:57", "norm:58"),
                reply.replace("57,", "\"57\","), reply.replace("57,", "58,"),
                reply.replace(world.toString(), UUID.randomUUID().toString()), reply.replace("survey", "gather"),
                reply.replace("foundry", "local"), reply.replace("reason", "other"),
                reply + "pause", "[]", "{", "null", "false")) {
            assertNull(request.selection(invalid), invalid);
        }
        for (String invalid : List.of("{}", "[]", "{\"paused\":false}", "{\"paused\":true,\"modelOff\":\"true\"}")) {
            assertNull(Controls.parse(invalid));
        }
        assertEquals("https://crossing-sync.mikegulik.com/minecraft/decide", HOSTED.toString());
        String secret = UUID.randomUUID().toString();
        assertThrows(IllegalArgumentException.class, () -> new DecisionClient(secret, secret));
    }

    @Test void exactWireShapesSeparateCredentialsBoundedRepliesAndOnly200Acknowledges() throws Exception {
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var calls = new ConcurrentLinkedQueue<List<String>>();
        var responseCode = new AtomicInteger(200);
        String secret = UUID.randomUUID().toString(), publisher = UUID.randomUUID().toString();
        server.createContext("/minecraft/", exchange -> {
            String path = exchange.getRequestURI().getPath();
            calls.add(List.of(exchange.getRequestMethod(), path, exchange.getRequestHeaders().getFirst("Authorization"),
                    new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8)));
            String body = switch (path) {
                case "/minecraft/decide" -> reply;
                case "/minecraft/sync" -> "{\"paused\":false,\"modelOff\":true}";
                default -> "{\"accepted\":true}";
            };
            int status = responseCode.get();
            if (status == 302) exchange.getResponseHeaders().add("Location", "/minecraft/sync");
            if (status == 999) body = reply + " ".repeat(5000);
            exchange.sendResponseHeaders(status == 999 ? 200 : status, 0);
            try (var stream = exchange.getResponseBody()) {
                stream.write(body.getBytes(StandardCharsets.UTF_8));
            }
        });
        server.start();
        URI uri = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + HOSTED.getPath());
        try (var client = new DecisionClient(secret, publisher, uri)) {
            var gson = new Gson();
            var event = new Outcome(world, "norm", 57, "survey", "norm:57", "foundry", "success", -1, -4, 0);
            var marker = new Marker("norm", -.25, -60, -3.5, "survey", "foundry", "norm:57", "success");
            var feed = new Feed(12345, false, false, List.of(marker));
            assertEquals(new Selection("survey", "foundry"), client.decide(request).get(5, TimeUnit.SECONDS));
            assertTrue(client.outcome(event).get(5, TimeUnit.SECONDS));
            assertEquals(new Controls(false, true), client.sync(feed).get(5, TimeUnit.SECONDS));
            assertEquals(List.of("POST", "/minecraft/decide", "Bearer " + secret, gson.toJson(request)), calls.remove());
            assertEquals(List.of("POST", "/minecraft/outcome", "Bearer " + secret, gson.toJson(event)), calls.remove());
            assertEquals(List.of("POST", "/minecraft/sync", "Bearer " + publisher, gson.toJson(feed)), calls.remove());
            assertEquals(Set.of("world", "actor", "version", "x", "z", "stock", "choices", "periodSeconds", "project"),
                    gson.toJsonTree(request).getAsJsonObject().keySet());
            assertEquals(Set.of("world", "actor", "version", "x", "z", "stock", "choice", "decisionId", "source", "result"),
                    gson.toJsonTree(event).getAsJsonObject().keySet());
            assertEquals(Set.of("time", "paused", "modelOff", "actors"), gson.toJsonTree(feed).getAsJsonObject().keySet());
            assertEquals(Set.of("id", "x", "y", "z", "action", "source", "decisionId", "result"),
                    gson.toJsonTree(marker).getAsJsonObject().keySet());
            for (int status : List.of(202, 302, 503)) {
                responseCode.set(status);
                assertFalse(client.outcome(event).get(5, TimeUnit.SECONDS));
            }
            assertEquals(3, calls.size());
            responseCode.set(999);
            assertNull(client.decide(request).get(5, TimeUnit.SECONDS));
        } finally {
            server.stop(0);
        }
    }
}
