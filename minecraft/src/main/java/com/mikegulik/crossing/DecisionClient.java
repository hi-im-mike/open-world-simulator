package com.mikegulik.crossing;

import com.google.gson.Gson;
import java.net.URI;
import java.net.http.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.Flow;

/** Private transport. Neither the remote host nor the path is configurable by players or the model. */
final class DecisionClient implements AutoCloseable {
    static final URI HOSTED = URI.create("https://crossing-sync.mikegulik.com/minecraft/decide");
    record Choice(String key, String label) {}
    record Outcome(String key, String result) {}
    record Selection(String key, String source) {}
    record Observation(String world, long version, String actor, String name, String role, String goal,
                       String location, int energy, String task, List<Choice> choices, List<Outcome> recent) {
        String reply(String key) { return world + " " + version + " " + actor + " " + key; }

        Selection selection(String response) {
            for (Choice choice : choices) {
                String expected = reply(choice.key);
                if (expected.equals(response)) return new Selection(choice.key, "loopback");
                if (response != null && response.startsWith(expected + " ")) {
                    String source = response.substring(expected.length() + 1);
                    if (source.matches("foundry|off|inactive|budget|provider|invalid|unavailable")) {
                        return new Selection(choice.key, source);
                    }
                }
            }
            return new Selection("work", "local");
        }
        String accept(String response) { return selection(response).key; }
    }

    private final HttpClient client;
    private final URI endpoint;
    private final String token;

    DecisionClient(String token, int port) {
        this(token, URI.create("http://127.0.0.1:" + port + "/decide"),
                HttpClient.newBuilder().proxy(HttpClient.Builder.NO_PROXY));
    }

    DecisionClient(String token) {
        this(token, HOSTED, HttpClient.newBuilder());
    }

    DecisionClient(String token, URI endpoint, HttpClient.Builder builder) {
        if (token == null || !token.matches("[a-zA-Z0-9_-]{32,128}")) {
            throw new IllegalArgumentException("Expected a separate decision token");
        }
        this.token = token;
        this.endpoint = endpoint;
        client = builder.followRedirects(HttpClient.Redirect.NEVER).connectTimeout(Duration.ofSeconds(3)).build();
    }

    CompletableFuture<String> request(Observation observation) {
        boolean hosted = endpoint.getScheme().equals("https");
        var request = HttpRequest.newBuilder(endpoint).timeout(Duration.ofSeconds(hosted ? 9 : 3))
                .header("Content-Type", "application/json").header("Authorization", "Bearer " + token)
                .POST(HttpRequest.BodyPublishers.ofString(new Gson().toJson(observation))).build();
        return client.sendAsync(request, info -> new Reply()).thenApply(response -> {
            if (response.statusCode() != 200 || response.body() == null) return null;
            boolean localFormat = observation.selection(response.body()).source.equals("loopback");
            return hosted == localFormat ? null : response.body();
        });
    }

    // An edge proxy may stream a short reply without Content-Length. Bound it as it arrives.
    private static final class Reply implements HttpResponse.BodySubscriber<String> {
        private final ByteBuffer buffer = ByteBuffer.allocate(128);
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
        public void onComplete() { result.complete(StandardCharsets.US_ASCII.decode(buffer.flip()).toString()); }
    }

    @Override public void close() { client.shutdownNow(); }
}
