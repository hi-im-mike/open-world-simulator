package com.mikegulik.crossing;

import static com.mikegulik.crossing.DecisionClient.*;
import static org.junit.jupiter.api.Assertions.*;

import java.io.File;
import java.net.URI;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

class AtlasContractTest {
    @Test @Timeout(30)
    void paperClientAndAtlasAgreeOnEveryExplorerAndReceipt() throws Exception {
        var process = new ProcessBuilder("python3", "-B", "-m", "world_adapter.test_minecraft")
                .directory(new File("..")).redirectError(ProcessBuilder.Redirect.INHERIT).start();
        try {
            int port = Integer.parseInt(process.inputReader().readLine());
            var endpoint = URI.create("http://127.0.0.1:" + port + HOSTED.getPath());
            var world = UUID.fromString("12345678-1234-1234-1234-123456789abc");
            try (var client = new DecisionClient("d".repeat(32), "p".repeat(32), endpoint)) {
                for (String actor : Settlement.IDS) {
                    var obs = new Observation(world, actor, 1, -2, 4, 4, List.of("survey", "explore"), 300,
                            new Project("depot-haystack", "wheat", 4, 4, 9, 64));
                    Selection reply = client.decide(obs).get(5, TimeUnit.SECONDS);
                    assertEquals(new Selection("explore", "foundry"), reply);
                    var event = new Outcome(world, actor, 1, reply.choice(), obs.id(), reply.source(),
                            "success", -8, 5, 4);
                    assertTrue(client.outcome(event).get(5, TimeUnit.SECONDS));
                }
            }
            assertTrue(process.waitFor(5, TimeUnit.SECONDS));
            assertEquals(0, process.exitValue());
        } finally {
            process.destroy();
        }
    }
}
