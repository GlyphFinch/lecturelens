package com.example.courselingo.ai.asr;

import static com.example.courselingo.ai.asr.TranscribedSegment.READING_WINDOW_MS;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.ArrayList;
import java.util.List;

/** Anchor reading cues to finished words only when they account for the entire cumulative transcript. */
final class BailianWordTimings {
    private BailianWordTimings() {}

    private record Token(int from, int to, long start, long end) {}

    static List<TranscribedSegment> cues(JsonNode sentence, String transcript, long durationMillis) {
        JsonNode words = sentence.path("words");
        if (transcript.isBlank() || !words.isArray() || !sentence.path("sentence_end").booleanValue()) {
            return List.of();
        }
        StringBuilder text = new StringBuilder();
        List<Token> tokens = new ArrayList<>();
        long previousEnd = 0;
        for (JsonNode word : words) {
            JsonNode punctuation = word.path("punctuation");
            if (!word.path("fixed").booleanValue() || !word.path("text").isTextual()
                || !(punctuation.isMissingNode() || punctuation.isTextual())) return List.of();
            long start = millis(word.path("begin_time"));
            long end = millis(word.path("end_time"));
            String part = word.path("text").textValue() + punctuation.asText("");
            int from = text.length();
            text.append(part);
            // Some tokens are just spaces. Keep them in the text, not as playback targets.
            if (part.isBlank()) continue;
            if (start < previousEnd || end <= start || start >= durationMillis) return List.of();
            tokens.add(new Token(from, text.length(), start, Math.min(end, durationMillis)));
            previousEnd = end;
        }
        // The provider can return only the last sentence's timings alongside a longer output.text.
        // A partial or revised word list must never discard or shift the preceding text.
        if (tokens.isEmpty() || !text.toString().strip().equals(transcript)) return List.of();

        List<TranscribedSegment> result = new ArrayList<>();
        for (int first = 0; first < tokens.size();) {
            int last = chooseEnd(tokens, text, first);
            Token left = tokens.get(first);
            Token right = tokens.get(last);
            result.add(new TranscribedSegment(result.size(), left.start(), right.end(),
                text.substring(left.from(), right.to()), TranscriptTimingSource.ASR, null));
            first = last + 1;
        }
        return List.copyOf(result);
    }

    private static long millis(JsonNode node) {
        return node.isIntegralNumber() && node.canConvertToLong() ? node.longValue() : -1;
    }

    // Prefer a sentence break within half a reading window, then a clause or a word.
    // Tokens may be subwords of a technical term. Never split them to meet a duration target.
    private static int chooseEnd(List<Token> tokens, StringBuilder text, int first) {
        long start = tokens.get(first).start();
        long best = Long.MAX_VALUE;
        int last = tokens.size() - 1;
        for (int i = first; i < tokens.size(); i++) {
            Token token = tokens.get(i);
            long distance = Math.abs(token.end() - start - READING_WINDOW_MS);
            if (token.end() - start > READING_WINDOW_MS && distance >= best) break;
            long penalty = 0;
            if (i < tokens.size() - 1) {
                int end = token.to();
                while (end > token.from() && Character.isWhitespace(text.charAt(end - 1))) end--;
                int cp = text.codePointBefore(end);
                boolean boundary = Character.isWhitespace(text.codePointAt(end))
                    || Character.isIdeographic(cp) || "。！？；：，、".indexOf(cp) >= 0;
                if (!boundary) continue;
                if (".!?。！？".indexOf(cp) < 0) {
                    penalty = ",;:，；：、".indexOf(cp) >= 0 ? READING_WINDOW_MS / 2 : READING_WINDOW_MS;
                }
                // Avoid stranding a short last phrase when it could stay with the preceding sentence.
                if (tokens.getLast().end() - token.end() < READING_WINDOW_MS / 3) penalty += READING_WINDOW_MS;
            }
            if (distance + penalty < best) {
                best = distance + penalty;
                last = i;
            }
        }
        return last;
    }
}
