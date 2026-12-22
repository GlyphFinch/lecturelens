package com.example.courselingo.task.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateAnalysisTaskRequest(
    @NotBlank(message = "uploadId cannot be blank")
    @Size(max = 64, message = "uploadId length cannot exceed 64")
    String uploadId,

    @NotBlank(message = "targetLanguage cannot be blank")
    @Size(max = 32, message = "targetLanguage length cannot exceed 32")
    String targetLanguage,

    @Size(max = 32, message = "sourceLanguage length cannot exceed 32")
    String sourceLanguage,

    boolean firstTaskOnly
) {
    public CreateAnalysisTaskRequest(String uploadId, String targetLanguage, String sourceLanguage) {
        this(uploadId, targetLanguage, sourceLanguage, false);
    }

    public CreateAnalysisTaskRequest(String uploadId, String targetLanguage) {
        this(uploadId, targetLanguage, "auto");
    }
}
