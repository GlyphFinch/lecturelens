package com.example.courselingo.study;

import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.evidence.CourseEvidence;
import com.example.courselingo.evidence.LearningScope;
import com.example.courselingo.evidence.CourseEvidenceService;
import com.example.courselingo.evidence.EvidenceIndexSynchronizer;
import com.example.courselingo.evidence.retrieval.DenseEvidenceClient;
import com.example.courselingo.task.service.LearningAvailability;
import java.util.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

@Service
public class StudyEvidenceAuthority {
    // Bound the internal transcript response including the envelope and an
    // escaped 128-character course id. Original speech always has priority.
    private static final long TIMELINE_BYTES = 2L * 1024 * 1024 - 2048;
    private final JdbcTemplate jdbc;
    private final CourseEvidenceService evidence;
    private final EvidenceIndexSynchronizer indexes;
    private final DenseEvidenceClient retrieval;
    public StudyEvidenceAuthority(JdbcTemplate jdbc,CourseEvidenceService evidence,EvidenceIndexSynchronizer indexes,DenseEvidenceClient retrieval) {
        this.jdbc=jdbc; this.evidence=evidence; this.indexes=indexes; this.retrieval=retrieval;
    }

    public long current(String taskId,Long owner,boolean ready) {
        var rows=jdbc.queryForList("SELECT content_revision,status,learning_ready_at FROM analysis_task WHERE id=? AND user_id=? AND deleted_at IS NULL",taskId,owner);
        if (rows.isEmpty()) throw new BusinessException(ErrorCode.TASK_NOT_FOUND);
        // SUCCEEDED, or RUNNING after this run published its subtitles (subtitles-ready learning).
        if (!LearningAvailability.learnable(rows.getFirst().get("status"),rows.getFirst().get("learning_ready_at")))
            throw new BusinessException(ErrorCode.TASK_INVALID_STATUS);
        long revision=((Number)rows.getFirst().get("content_revision")).longValue();
        if (ready && !indexes.status(taskId,owner).servable()) throw new BusinessException(ErrorCode.STUDY_INDEX_NOT_READY);
        return revision;
    }

    // Re-read the entire visible set at once, before and after the Agent call.
    public Map<String,Long> readableCourses(long owner, Set<String> ids) {
        if (ids.isEmpty()) return Map.of();
        var placeholders = String.join(",", Collections.nCopies(ids.size(), "?"));
        var args = new ArrayList<Object>();
        args.add(owner);
        args.addAll(ids);
        var rows = jdbc.queryForList("""
            SELECT id,content_revision,status,learning_ready_at FROM analysis_task
            WHERE user_id=? AND deleted_at IS NULL AND id IN (""" + placeholders + ")", args.toArray());
        var revisions = new LinkedHashMap<String,Long>();
        for (var row : rows) {
            String id = (String)row.get("id");
            // MySQL collation may match an id differing in case.
            if (ids.contains(id) && LearningAvailability.learnable(row.get("status"),row.get("learning_ready_at"))) {
                revisions.put(id,((Number)row.get("content_revision")).longValue());
            }
        }
        return revisions;
    }

    public LearningScope validateScope(String taskId, Long owner, long revision, LearningScope scope) {
        return scope == null ? null : LearningScope.validate(scope, revision, sources(taskId, owner, scope));
    }

    private List<CourseEvidence> sources(String taskId, Long owner, LearningScope scope) {
        return scope != null && scope.strictSegments() ? evidence.selected(taskId, owner, scope)
            : evidence.current(taskId, owner);
    }

    public record Passage(long revision, List<Line> sources) {}
    public record Line(String evidence_id, long start_ms, long end_ms, String text) {}
    public record Between(long revision, String left, String right, int total, List<Line> sources) {}

    // A gap between two citations may contain the entire method. Offer actual
    // speech for review, without adding any of it to an exercise scope.
    public Between between(String taskId, long owner, long revision, String left, String right) {
        if (revision < 0 || left == null || right == null || left.isBlank() || right.isBlank()
                || left.equals(right)) throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        if (current(taskId, owner, false) != revision) throw new BusinessException(ErrorCode.STUDY_CONFLICT);
        var speech = currentSpeech(taskId, owner, revision);
        int start = -1, stop = -1;
        for (int i = 0; i < speech.size(); i++) {
            var id = speech.get(i).evidenceId();
            if (id.equals(left)) start = i;
            if (id.equals(right)) stop = i;
        }
        if (start < 0 || stop < 0) throw new BusinessException(ErrorCode.STUDY_NOT_FOUND);
        if (start >= stop) throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        // At most one selectable page per click. The last cue is the next
        // left boundary if a student needs to keep reading.
        var lines = lines(speech, start + 1, Math.min(stop, start + 1 + LearningScope.MAX_SEGMENTS));
        if (current(taskId, owner, false) != revision) throw new BusinessException(ErrorCode.STUDY_CONFLICT);
        return new Between(revision, left, right, stop - start - 1, lines);
    }

    private List<CourseEvidence> currentSpeech(String taskId, long owner, long revision) {
        return speech(evidence.current(taskId, owner).stream()
            .filter(e -> e.revision() == revision && e.retrievable() && e.endMs() > e.startMs()).toList());
    }

    private static List<Line> lines(List<CourseEvidence> speech, int start, int stop) {
        return speech.subList(start,stop).stream()
            .map(e -> new Line(e.evidenceId(), e.startMs(), e.endMs(), e.normalizedText())).toList();
    }

    public Passage passage(String taskId, long owner, long startMs, long endMs) {
        if (startMs < 0 || endMs <= startMs) throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        long revision = current(taskId, owner, false);
        var speech = currentSpeech(taskId, owner, revision);
        // A displayed timestamp can be stale or ambiguous. Never substitute the closest cue.
        int anchor = -1;
        for (int i = 0; i < speech.size(); i++) {
            var line = speech.get(i);
            if (line.startMs() != startMs || line.endMs() != endMs) continue;
            if (anchor >= 0) throw new BusinessException(ErrorCode.STUDY_CONFLICT);
            anchor = i;
        }
        if (anchor < 0) throw new BusinessException(ErrorCode.STUDY_NOT_FOUND);
        // Show the same adjacent context as Tutor focus, in playback order for selection.
        var lines = lines(speech, Math.max(0, anchor-1), Math.min(speech.size(), anchor+2));
        if (current(taskId, owner, false) != revision) throw new BusinessException(ErrorCode.STUDY_CONFLICT);
        return new Passage(revision, lines);
    }

    private static List<CourseEvidence> speech(List<CourseEvidence> all) {
        return all.stream().filter(e -> "SUBTITLE".equals(e.sourceType()))
            .sorted(Comparator.comparingLong(CourseEvidence::startMs)
                .thenComparingLong(CourseEvidence::endMs).thenComparing(CourseEvidence::evidenceId))
            .toList();
    }

    public Map<String,Object> execute(Request request) {
        if (request.owner_id()==null || request.owner_id()<1 || request.course_id()==null || request.course_id().length()>128
                || request.revision()<0 || request.action()==null) throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        requireVersion(request);
        var authorized = request.learning_scope()==null && "CHECK".equals(request.action()) ? List.<CourseEvidence>of()
            : sources(request.course_id(),request.owner_id(),request.learning_scope()).stream().filter(CourseEvidence::retrievable).toList();
        var scope=LearningScope.validate(request.learning_scope(),request.revision(),authorized);
        if (Boolean.TRUE.equals(request.expand_to_course()) && (!"SEARCH".equals(request.action()) || scope==null || !scope.permitsExpansion()))
            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
        List<CourseEvidence> selected=List.of();
        List<CourseEvidence> navigation = List.of();
        boolean timelineComplete = false;
        if (!"CHECK".equals(request.action())) {
            var all=scope==null ? authorized : scope.select(authorized,
                scope.permitsExpansion() && (!"SEARCH".equals(request.action()) || Boolean.TRUE.equals(request.expand_to_course())));
            switch (request.action()) {
                case "TUTOR_TIMELINE" -> {
                    // This is an internal, signed view of a whole course. A strict selection
                    // must never become a transcript request, even from a newer client.
                    if (scope != null || request.query() != null || request.start_ms() != null
                            || request.end_ms() != null || request.evidence_ids() != null
                            || request.evidence_id() != null || request.tutor_strategy() != null) {
                        throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
                    }
                    var originals = speech(all);
                    // Bound the internal HTTP response (including ids and timestamps).
                    // Fall back to signed ranked reads for oversized recordings. Never send
                    // a prefix that the caller could mistake for the whole lesson.
                    long remaining = TIMELINE_BYTES - timelineBytes(originals);
                    timelineComplete = remaining >= 0;
                    if (timelineComplete) {
                        selected = originals;
                        // Search aliases are not authoritative speech. Keep them out of
                        // the evidence array even if they cover exactly the same time.
                        var hints = all.stream().filter(e -> "SUBTITLE_TRANSLATION".equals(e.sourceType())
                            || "OCR".equals(e.sourceType())).toList();
                        if (timelineBytes(hints) <= remaining) navigation = hints;
                    }
                }
                case "SEARCH" -> {
                    if (request.query()==null || request.query().isBlank() || request.query().length()>500
                            || (request.start_ms()==null)!=(request.end_ms()==null)
                            || (request.start_ms()!=null && (request.start_ms()<0 || request.end_ms()<request.start_ms()))) {
                        throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
                    }
                    if (request.tutor_strategy()!=null) {
                        // The expanded search is only for whole-course exercises. Never discard
                        // an explicit time filter or let nearby speech broaden selected segments.
                        if (request.tutor_strategy()!=TutorStrategy.HYBRID_8_NEIGHBORS
                            || request.start_ms()!=null || (scope!=null && !"course".equals(scope.kind())))
                            throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
                        selected=tutorSearch(request,all);
                        break;
                    }
                    var hits=retrieval.retrieve(request.course_id(),request.owner_id(),all,request.query(),request.start_ms(),request.end_ms(),4);
                    selected=searchContext(all,hits,request.start_ms(),request.end_ms());
                }
                case "TUTOR_SEARCH" -> {
                    if (scope != null || request.query() == null || request.query().isBlank()
                            || request.query().length() > 500 || request.start_ms() != null || request.end_ms() != null
                            || request.tutor_strategy() == null) {
                        throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
                    }
                    selected = tutorSearch(request, all);
                }
                case "READ" -> {
                    var ids=request.evidence_ids();
                    if (ids==null || ids.size()>8 || ids.stream().anyMatch(Objects::isNull)) throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
                    var wanted=new HashSet<>(ids);
                    selected=all.stream().filter(e->wanted.contains(e.evidenceId())).toList();
                    if (selected.size()!=wanted.size()) throw new BusinessException(ErrorCode.STUDY_NOT_FOUND);
                }
                case "TUTOR_FOCUS" -> {
                    Long at = request.start_ms();
                    if (at == null || at < 0 || request.end_ms() != null || scope != null)
                        throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
                    // A time is a hint, never a grant. Resolve only original speech in this revision.
                    var speech = speech(all);
                    for (int i = 0; i < speech.size(); i++) {
                        var line = speech.get(i);
                        if (line.startMs() <= at && at < line.endMs()) {
                            var window = new ArrayList<CourseEvidence>();
                            window.add(line);
                            if (i > 0) window.add(speech.get(i - 1));
                            if (i + 1 < speech.size()) window.add(speech.get(i + 1));
                            selected = window;
                            break;
                        }
                    }
                }
                case "WINDOW" -> {
                    if (request.evidence_id()==null) throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
                    var anchor=all.stream().filter(e->e.evidenceId().equals(request.evidence_id())).findFirst()
                        .orElseThrow(()->new BusinessException(ErrorCode.STUDY_NOT_FOUND));
                    var timeline=timeline(all,anchor);
                    int position=timeline.indexOf(anchor);
                    selected=timeline.subList(Math.max(0,position-1),Math.min(timeline.size(),position+2));
                }
                default -> throw new BusinessException(ErrorCode.COMMON_BAD_REQUEST);
            }
        }
        requireVersion(request); // Source may change during retrieval; never return stale context.
        var result=new LinkedHashMap<String,Object>(Map.of("owner_id",request.owner_id(),"course_id",request.course_id(),"revision",request.revision(),
            "evidence",wireRows(selected, "TUTOR_TIMELINE".equals(request.action()))));
        if ("TUTOR_TIMELINE".equals(request.action())) {
            result.put("complete", timelineComplete);
            result.put("navigation", wireRows(navigation, true));
        }
        if(scope!=null) result.put("learning_scope",scope);
        return result;
    }

    private static List<Map<String, Object>> wireRows(List<CourseEvidence> rows, boolean full) {
        return rows.stream().map(e -> Map.<String, Object>of("evidence_id", e.evidenceId(),
            "text", full ? e.normalizedText() : bounded(e.normalizedText()),
            "start_ms", e.startMs(), "end_ms", e.endMs(), "source_type", e.sourceType())).toList();
    }

    private static long timelineBytes(List<CourseEvidence> rows) {
        long size = 0;
        for (var row : rows) {
            // JSON keys, separators, two long timestamps, SHA-256 id and source type.
            size += 224;
            String text = row.normalizedText();
            for (int i = 0; i < text.length() && size <= TIMELINE_BYTES; i++) {
                char c = text.charAt(i);
                if (c < 32 || Character.isSurrogate(c)) size += 6;
                else if (c == '"' || c == '\\') size += 2;
                else size += c < 128 ? 1 : c < 2048 ? 2 : 3;
            }
            if (size > TIMELINE_BYTES) break;
        }
        return size;
    }
    private List<CourseEvidence> tutorSearch(Request request, List<CourseEvidence> all) {
        int page = TutorEvidenceRanking.SEARCH_PAGE;
        var dense = retrieval.retrieve(request.course_id(), request.owner_id(), all, request.query(), null, null, page);
        if (request.tutor_strategy() == TutorStrategy.DENSE_8) return dense;
        // The dense service's authenticated request stays capped at eight results.
        // Excluding the first page yields the next page under the same course revision and rank order.
        var firstIds = dense.stream().map(CourseEvidence::evidenceId).collect(java.util.stream.Collectors.toSet());
        var rest = all.stream().filter(e -> !firstIds.contains(e.evidenceId())).toList();
        var candidates = new ArrayList<>(dense);
        if (dense.size() == page && !rest.isEmpty()) {
            candidates.addAll(retrieval.retrieve(request.course_id(), request.owner_id(), rest,
                request.query(), null, null, page));
        }
        int limit = request.tutor_strategy() == TutorStrategy.HYBRID_16 ? TutorEvidenceRanking.MAX_CONTEXT : page;
        var ranked = TutorEvidenceRanking.hybrid(all, candidates, request.query(), limit);
        return request.tutor_strategy() == TutorStrategy.HYBRID_8_NEIGHBORS
            ? TutorEvidenceRanking.adjacent(all, ranked) : ranked;
    }

    public enum TutorStrategy { DENSE_8, HYBRID_8, HYBRID_16, HYBRID_8_NEIGHBORS }

    private static List<CourseEvidence> timeline(List<CourseEvidence> all,CourseEvidence anchor) {
        return all.stream().filter(e->e.sourceType().equals(anchor.sourceType()))
            .sorted(Comparator.comparingLong(CourseEvidence::startMs).thenComparingLong(CourseEvidence::endMs)).toList();
    }
    private static List<CourseEvidence> searchContext(List<CourseEvidence> all,List<CourseEvidence> hits,Long start,Long end) {
        var selected=new LinkedHashMap<String,CourseEvidence>();
        for(var hit:hits) {
            // Prefer the original speech when both it and its translation match. Translation
            // can omit a clause; the original also leaves room for the adjacent explanation.
            var canonical="SUBTITLE_TRANSLATION".equals(hit.sourceType()) ? all.stream()
                .filter(e->"SUBTITLE".equals(e.sourceType()) && e.startMs()==hit.startMs() && e.endMs()==hit.endMs())
                .findFirst().orElse(hit) : hit;
            selected.putIfAbsent(canonical.evidenceId(),canonical);
        }
        var anchors=List.copyOf(selected.values());
        // Keep ranked hits, then complete their immediate context without another model call.
        // Respect an explicitly requested time window and do not cross modality boundaries.
        for(int direction:new int[]{1,-1}) for(var anchor:anchors) {
            var timeline=timeline(all,anchor);
            int neighbor=timeline.indexOf(anchor)+direction;
            if(neighbor>=0 && neighbor<timeline.size() && selected.size()<8) {
                var item=timeline.get(neighbor);
                if(start==null || (item.endMs()>=start && item.startMs()<=end)) selected.putIfAbsent(item.evidenceId(),item);
            }
        }
        return List.copyOf(selected.values());
    }
    private void requireVersion(Request request) {
        boolean directRead = "READ".equals(request.action()) && request.learning_scope() != null
            && request.learning_scope().strictSegments();
        boolean needsIndex = !"CHECK".equals(request.action()) && !directRead;
        if (current(request.course_id(),request.owner_id(),needsIndex)!=request.revision()) throw new BusinessException(ErrorCode.STUDY_CONFLICT);
    }
    private static String bounded(String text) { return text.length()>1200 ? text.substring(0,1200) : text; }
    public record Request(Long owner_id,String course_id,long revision,String action,String query,Long start_ms,Long end_ms,
                          List<String> evidence_ids,String evidence_id,LearningScope learning_scope,Boolean expand_to_course,
                          TutorStrategy tutor_strategy) {
        public Request(Long owner_id,String course_id,long revision,String action,String query,Long start_ms,Long end_ms,
                       List<String> evidence_ids,String evidence_id,LearningScope learning_scope,Boolean expand_to_course) {
            this(owner_id,course_id,revision,action,query,start_ms,end_ms,evidence_ids,evidence_id,learning_scope,expand_to_course,null);
        }
        public Request(Long owner_id,String course_id,long revision,String action,String query,Long start_ms,Long end_ms,
                       List<String> evidence_ids,String evidence_id) {
            this(owner_id,course_id,revision,action,query,start_ms,end_ms,evidence_ids,evidence_id,null,null,null);
        }
    }
}
