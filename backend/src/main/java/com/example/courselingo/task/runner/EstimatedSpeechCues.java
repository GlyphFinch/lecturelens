package com.example.courselingo.task.runner;

import com.example.courselingo.ai.asr.TranscribedSegment;
import com.example.courselingo.media.SilenceAudioChunkPlanner.Silence;
import java.text.BreakIterator;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** Reading and citation windows within an untimed transcript, never provider timestamps. */
final class EstimatedSpeechCues {
    private static final long MAX_PAUSE_DISTANCE_MS = 500;

    private EstimatedSpeechCues() { }

    static void append(List<TranscribedSegment> output, long start, long end, String text) {
        append(output, start, end, text, List.of());
    }

    static void append(List<TranscribedSegment> output, long start, long end, String text, List<Silence> pauses) {
        long duration = end - start;
        long quiet = 0;
        for (var pause : pauses) {
            quiet += Math.max(0, Math.min(pause.end(), end) - Math.max(pause.start(), start));
        }
        long speech = duration - quiet;
        BreakIterator sentences = BreakIterator.getSentenceInstance(Locale.ROOT);
        sentences.setText(text);
        var breaks = new ArrayList<Integer>();
        for (int at = sentences.next(); at != BreakIterator.DONE; at = sentences.next()) breaks.add(at);
        // Speech rate is only an estimate. Keep all text, choose the nearest sentence
        // boundary to each target and never move a cue across its measured audio window.
        int from = 0;
        long previous = start;
        int windows = (int) Math.min(breaks.size(), Math.max(1, Math.round((double) duration / TranscribedSegment.READING_WINDOW_MS)));
        int cursor = 0;
        for (int i = 1; i <= windows; i++) {
            double target = (double) text.length() * i / windows;
            while (cursor + 1 < breaks.size() && target - breaks.get(cursor) >= breaks.get(cursor + 1) - target) cursor++;
            int to = breaks.get(cursor);
            if (to == from) continue;
            long until = to == text.length() || speech <= 0
                ? start + Math.round((double) duration * to / text.length())
                : speechBoundary(start, end, Math.round((double) speech * to / text.length()), pauses);
            if (until <= previous || (until == end && to < text.length())) continue;
            String part = text.substring(from, to).strip();
            if (part.isEmpty()) continue;
            output.add(new TranscribedSegment(output.size(), previous, until, part));
            previous = until;
            from = to;
        }
    }

    // Invert elapsed speaking time, excluding pauses. Prefer a nearby breath before the
    // next sentence, but never snap a replay point more than half a second away.
    private static long speechBoundary(long start, long end, long elapsed, List<Silence> pauses) {
        long at = start + elapsed;
        long nearest = -1;
        long best = MAX_PAUSE_DISTANCE_MS + 1;
        for (var pause : pauses) {
            long left = Math.max(start, pause.start());
            long right = Math.min(end, pause.end());
            if (right <= left) continue;
            long gap = Math.abs(at - left);
            if (left > start && right < end && gap < best) {
                nearest = (left + right) / 2;
                best = gap;
            }
            if (at < left) break;
            at += right - left;
        }
        return nearest >= 0 ? nearest : at;
    }
}
