package com.example.courselingo.upload.dto;

import java.time.LocalDateTime;
import java.util.List;

public record PendingUploads(List<Item> items, boolean hasMore) {
    public record Item(String uploadId, String filename, long sizeBytes, LocalDateTime uploadedAt) {}
}
