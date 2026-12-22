package com.example.courselingo.subtitle.service;

import com.example.courselingo.ai.asr.TranscribedSegment;
import com.example.courselingo.subtitle.domain.SubtitleSegment;
import com.example.courselingo.systemmodel.SystemModelExecutionRef;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

record ValidatedTranslationCommand(
    String taskId,
    Long userId,
    String sourceLanguage,
    String targetLanguage,
    String requestId,
    SystemModelExecutionRef execution,
    Map<Integer, ContextRow> context,
    int inputBudget
) {
    ValidatedTranslationCommand(String taskId, Long userId, String sourceLanguage, String targetLanguage, String requestId) {
        this(taskId, userId, sourceLanguage, targetLanguage, requestId, null);
    }

    ValidatedTranslationCommand(String taskId, Long userId, String sourceLanguage, String targetLanguage,
                                String requestId, SystemModelExecutionRef execution) {
        this(taskId, userId, sourceLanguage, targetLanguage, requestId, execution, Map.of(), 0);
    }

    ValidatedTranslationCommand withExecution(SystemModelExecutionRef execution) {
        return new ValidatedTranslationCommand(
            taskId, userId, sourceLanguage, targetLanguage, requestId, execution, context, inputBudget);
    }

    record ContextRow(String text, Long start, Long end) {
        ContextRow(SubtitleSegment row) { this(row.getText(), row.getStartMillis(), row.getEndMillis()); }
    }

    String neighbour(SubtitleSegment row, int direction) {
        var here = context.get(row.getSegmentIndex());
        var other = context.get(row.getSegmentIndex() + direction);
        if (here == null || other == null) return null;
        var left = direction < 0 ? other : here;
        var right = direction < 0 ? here : other;
        // More than a complete reading window of silence starts a new passage.
        if (left.end() != null && right.start() != null
            && right.start() - left.end() >= TranscribedSegment.READING_WINDOW_MS) return null;
        return other.text();
    }

    // Share only rows already authorized for this translation, including when a batch is split.
    ValidatedTranslationCommand withContext(List<SubtitleSegment> source, int budget) {
        var rows = source.stream()
            .filter(row -> "ESTIMATED".equals(row.getTimingSource()) || "ASR".equals(row.getTimingSource()))
            .collect(Collectors.toUnmodifiableMap(SubtitleSegment::getSegmentIndex, ContextRow::new));
        return new ValidatedTranslationCommand(
            taskId, userId, sourceLanguage, targetLanguage, requestId, execution, rows, budget);
    }
}
