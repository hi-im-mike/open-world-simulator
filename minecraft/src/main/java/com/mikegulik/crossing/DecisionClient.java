package com.mikegulik.crossing;

import com.google.gson.Gson;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.CompletableFuture;

/** Private, optional loopback transport. No Paper objects, publisher token or owner commands. */
final class DecisionClient implements AutoCloseable {
    record Choice(String key, String label) {}
    record Outcome(String key, String result) {}
    record Observation(String world, long version, String actor, String name, String role, String goal,
                       String location, int energy, String task, List<Choice> choices, List<Outcome> recent) {
        String reply(String key) { return world + " " + version + " " + actor + " " + key; }

        String accept(String response) {
            for (Choice choice : choices) {
                if (reply(choice.key).equals(response)) return choice.key;
            }
            return "work"; // Includes stale, cross-world, malformed and unavailable replies.
        }
    }

    private final HttpClient client;
    private final URI endpoint;
    private final String token;

    DecisionClient(String token, int port) {
        if (token == null || !token.matches("[a-zA-Z0-9_-]{32,128}")) {
            throw new IllegalArgumentException("Expected a separate decision token");
        }
        this.token = token;
        endpoint = URI.create("http://127.0.0.1:" + port + "/decide");
        client = HttpClient.newBuilder().proxy(HttpClient.Builder.NO_PROXY)
                .connectTimeout(Duration.ofSeconds(1)).build();
    }

    CompletableFuture<String> request(Observation observation) {
        var request = HttpRequest.newBuilder(endpoint).timeout(Duration.ofSeconds(3))
                .header("Content-Type", "application/json").header("Authorization", "Bearer " + token)
                .POST(HttpRequest.BodyPublishers.ofString(new Gson().toJson(observation))).build();
        HttpResponse.BodyHandler<String> intent = info -> {
            long length = info.headers().firstValueAsLong("Content-Length").orElse(-1);
            if (info.statusCode() != 200 || length < 1 || length > 128
                    || info.headers().firstValue("Transfer-Encoding").isPresent()) {
                return HttpResponse.BodySubscribers.replacing(null);
            }
            return HttpResponse.BodySubscribers.ofString(StandardCharsets.US_ASCII);
        };
        return client.sendAsync(request, intent).thenApply(HttpResponse::body);
    }

    @Override public void close() { client.shutdownNow(); }
}
