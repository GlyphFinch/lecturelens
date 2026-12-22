package com.example.courselingo.upload.service;

import java.nio.file.Path;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.ConstructorBinding;

@ConfigurationProperties(prefix = "courselingo.upload")
public record ChunkStagingProperties(Path chunkStagingDir, boolean retainStoredChunks) {
    @ConstructorBinding
    public ChunkStagingProperties {}

    public ChunkStagingProperties(Path dir) {
        this(dir, false);
    }
}
