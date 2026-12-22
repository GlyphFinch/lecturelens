package com.example.courselingo.learning.service;

import com.example.courselingo.learning.dto.KeyPointItem;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

/** Preserve complete, ordered excerpts without presenting invented definitions or questions as course material. */
final class LearningPackageFallbackFactory {
    private static final ObjectMapper MAPPER = new ObjectMapper();
    private static final Pattern NON_LESSON = Pattern.compile(
        "(?iu)^(?:hello\\b|hi everyone\\b|welcome (?:to|back)\\b|thanks? for (?:watching|joining)\\b|my name is\\b"
        + "|大家好|同学们好|欢迎(?:大家|来到|回来)|感谢(?:大家|收看|观看)|我是[\\p{L} .·]+[。！.!]?$|我叫|好了[，,]|嗯[，,])");
    private static final Pattern EXPLANATION = Pattern.compile(
        "(?iu)因为|因此|如果|条件|原理|意味着|称为|复杂度|代价|\\b(?:because|therefore|means|requires|unless|cost|defined as)\\b");

    private LearningPackageFallbackFactory() { }

    static LearningPackageResponseParser.ParsedLearningPackage build(
        String evidenceText, String targetLanguage, LearningPackageQualityProfile profile
    ) {
        boolean chinese = targetLanguage != null && targetLanguage.toLowerCase(Locale.ROOT).startsWith("zh");
        var unique = new LinkedHashMap<String, String>();
        for (String part : (evidenceText == null ? "" : evidenceText).split("(?<=[!?。！？])|(?<=\\.)\\s+|[\\r\\n]+")) {
            String text = part.strip().replaceAll("\\s+", " ");
            if (!text.isEmpty() && !LearningPackageSensitiveDataValidator.containsSensitiveData(text)
                && !NON_LESSON.matcher(text).find() && text.codePoints().anyMatch(Character::isLetter)) {
                unique.putIfAbsent(text.toLowerCase(Locale.ROOT), text);
            }
        }
        var sentences = List.copyOf(unique.values());
        int count = Math.min(profile.keyPointsMax(), sentences.size());
        List<KeyPointItem> points = new ArrayList<>();
        StringBuilder summary = new StringBuilder();
        // One passage per chronological window. On ties keep the introduction and the final conclusion.
        for (int i = 0; i < count; i++) {
            int from = i * sentences.size() / count;
            int to = (i + 1) * sentences.size() / count;
            String choice = sentences.get(i == count - 1 ? to - 1 : from);
            for (String text : sentences.subList(from, to)) {
                if (EXPLANATION.matcher(text).find()) { choice = text; break; }
            }
            if (choice.length() > profile.summaryMax()) continue;
            points.add(new KeyPointItem(points.size() + 1, choice));
        }
        // Share the summary's reading budget across the opening, conclusion and supporting passages.
        for (int i = 0; i < points.size(); i++) {
            String sentence = points.get(i).text();
            if (i == 0 || i == points.size() - 1 || i == points.size() / 2) {
                if (summary.length() + sentence.length() + (summary.isEmpty() ? 0 : 1) > profile.summaryMax()) continue;
                if (!summary.isEmpty()) summary.append(' ');
                summary.append(sentence);
            }
        }
        if (summary.isEmpty()) {
            summary.append(chinese ? "没有适合摘录的完整讲解，请查看课程原文。" : "No suitable excerpt. Review the transcript.");
        }
        if (points.isEmpty()) points.add(new KeyPointItem(1, summary.toString()));
        try {
            return new LearningPackageResponseParser.ParsedLearningPackage(
                chinese ? "课程摘录（自动摘要未通过校验）" : "Course excerpts (summary unavailable)",
                summary.toString(), MAPPER.writeValueAsString(points), "[]", "[]"
            );
        } catch (JsonProcessingException error) {
            throw new IllegalStateException("Unable to serialize course excerpts", error);
        }
    }
}
