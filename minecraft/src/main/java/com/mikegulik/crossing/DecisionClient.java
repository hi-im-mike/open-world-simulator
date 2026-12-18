package com.mikegulik.crossing;

import com.google.gson.*;
import java.net.URI;
import java.net.http.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;

/** Private transport. Neither the remote host nor the path is configurable by players or the model. */
final class DecisionClient implements Crossing.Transport, AutoCloseable {
    static final URI HOSTED = URI.create("https://crossing-sync.mikegulik.com/minecraft/decide");
    private static final Gson JSON = new GsonBuilder().setStrictness(Strictness.STRICT).create();
    record Selection(String choice, String source) {}
    record Outcome(UUID world, String actor, long version, String choice, String decisionId,
                   String source, String result, int x, int z, int stock) {}
    record Survival(int y, int food, int wood, int stone, boolean night) {}
    record Observation(UUID world, String actor, long version, int x, int z, int stock, List<String> choices,
                       int periodSeconds, Survival survival) {
        String id() { return actor + ":" + version; }
        Selection selection(String body) {
            if (body == null) return null;
            try {
                var reply = JSON.fromJson(body, JsonObject.class);
                if (reply == null || !new JsonPrimitive(world.toString()).equals(reply.get("world"))
                        || !new JsonPrimitive(actor).equals(reply.get("actor"))
                        || !Long.toString(version).equals(String.valueOf(reply.get("version")))
                        || !new JsonPrimitive(id()).equals(reply.get("decisionId"))
                        || !isString(reply, "choice") || !isString(reply, "source") || !isString(reply, "reason")) return null;
                String key = reply.get("choice").getAsString(), source = reply.get("source").getAsString();
                return choices.contains(key) && source.matches("foundry|rules") ? new Selection(key, source) : null;
            } catch (JsonParseException invalid) {
                return null;
            }
        }
        private boolean isString(JsonObject reply, String name) {
            return reply.has(name) && reply.get(name).isJsonPrimitive() && reply.getAsJsonPrimitive(name).isString();
        }
    }
    record Marker(String id, double x, double y, double z, String action, String source, String decisionId,
                  String result, int food, int wood, int stone) {}
    record Feed(long time, boolean paused, boolean modelOff, List<Marker> actors) {}
    record Controls(boolean paused, boolean modelOff) {
        static Controls parse(String body) {
            if (body == null) return null;
            try {
                var reply = JSON.fromJson(body, JsonObject.class);
                if (reply == null) return null;
                for (String key : List.of("paused", "modelOff")) {
                    if (!reply.has(key) || !reply.get(key).isJsonPrimitive()
                            || !reply.getAsJsonPrimitive(key).isBoolean()) return null;
                }
                return new Controls(reply.get("paused").getAsBoolean(), reply.get("modelOff").getAsBoolean());
            } catch (JsonParseException invalid) {
                return null;
            }
        }
    }

    private final HttpClient client;
    private final URI endpoint;
    private final String decision, publisher;

    DecisionClient(String decision, String publisher) {
        this(decision, publisher, HOSTED);
    }

    DecisionClient(String decision, String publisher, URI endpoint) {
        if (!validToken(decision) || !validToken(publisher) || decision.equals(publisher)) {
            throw new IllegalArgumentException("Expected separate decision and publisher tokens");
        }
        this.decision = decision;
        this.publisher = publisher;
        this.endpoint = endpoint;
        client = HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NEVER)
                .connectTimeout(Duration.ofSeconds(3)).build();
    }

    static boolean validToken(String value) {
        return value != null && value.matches("[a-zA-Z0-9_-]{32,128}");
    }

    public CompletableFuture<Selection> decide(Observation observation) {
        return post(endpoint, decision, observation, 18).thenApply(observation::selection);
    }
    public CompletableFuture<Boolean> outcome(Outcome outcome) {
        return post(endpoint.resolve("outcome"), decision, outcome, 9).thenApply(body -> body != null);
    }
    CompletableFuture<Controls> sync(Feed feed) {
        return post(endpoint.resolve("sync"), publisher, feed, 4).thenApply(Controls::parse);
    }

    private CompletableFuture<String> post(URI uri, String token, Object payload, int seconds) {
        var request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(seconds))
                .header("Content-Type", "application/json").header("Authorization", "Bearer " + token)
                .POST(HttpRequest.BodyPublishers.ofString(JSON.toJson(payload))).build();
        return client.sendAsync(request, info -> new Reply()).orTimeout(seconds, TimeUnit.SECONDS)
                .thenApply(response -> response.statusCode() == 200 ? response.body() : null)
                .exceptionally(error -> null);
    }

    // An edge proxy may stream a short reply without Content-Length. Bound it as it arrives.
    private static final class Reply implements HttpResponse.BodySubscriber<String> {
        private final ByteBuffer buffer = ByteBuffer.allocate(4096);
        private final CompletableFuture<String> result = new CompletableFuture<>();
        private Flow.Subscription stream;
        public CompletableFuture<String> getBody() { return result; }
        public void onSubscribe(Flow.Subscription subscription) {
            stream = subscription;
            stream.request(Long.MAX_VALUE);
        }
        public void onNext(List<ByteBuffer> chunks) {
            for (var chunk : chunks) {
                if (chunk.remaining() > buffer.remaining()) {
                    stream.cancel();
                    result.complete(null);
                    return;
                }
                buffer.put(chunk);
            }
        }
        public void onError(Throwable error) { result.complete(null); }
        public void onComplete() { result.complete(StandardCharsets.UTF_8.decode(buffer.flip()).toString()); }
    }

    @Override public void close() { client.shutdownNow(); }
}
