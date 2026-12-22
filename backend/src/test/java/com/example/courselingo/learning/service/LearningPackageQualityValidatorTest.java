package com.example.courselingo.learning.service;

import static org.assertj.core.api.Assertions.assertThat;

import com.example.courselingo.ai.llm.DemoMockLlmProvider;
import com.example.courselingo.ai.llm.LlmMessage;
import com.example.courselingo.ai.llm.LlmRequest;
import com.example.courselingo.ai.llm.LlmResponseFormat;
import com.example.courselingo.ai.llm.LlmRole;
import com.example.courselingo.subtitle.domain.SubtitleSegment;
import java.time.Duration;
import java.util.Map;
import java.util.stream.IntStream;
import java.util.List;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.example.courselingo.learning.dto.KeyPointItem;
import org.junit.jupiter.api.Test;

class LearningPackageQualityValidatorTest {

    private static final LearningPackageQualityProfile LONG = new LearningPackageQualityProfile(
        "LONG", 220, 800, 6, 12, 8, 15, 5, 8, false
    );

    @Test
    void demoPackagePassesThePublicationGateWithFineGrainedSubtitles() {
        var segments = IntStream.rangeClosed(1, 36).mapToObj(index -> {
            var subtitle = new SubtitleSegment();
            subtitle.setEndMillis(index * 5000L);
            return subtitle;
        }).toList();
        var tier = LearningPackageQualityProfile.from(segments, List.of(), new LearningPackageProperties());
        assertThat(tier.tier()).isEqualTo("SHORT");
        var request = new LlmRequest(
            "req_demo", "task_demo", List.of(new LlmMessage(LlmRole.USER, "demo")),
            Duration.ofSeconds(5), 0.0, 1024, Map.of("sourceSegmentCount", segments.size()),
            LlmResponseFormat.JSON_OBJECT
        );
        var content = new DemoMockLlmProvider().generate(request).content();
        var parsed = new LearningPackageResponseParser().parse(content, "zh-CN");
        var report = LearningPackageQualityValidator.validate(parsed, tier, "zh-CN");
        assertThat(report.valid()).as(report.promptText()).isTrue();
    }

    @Test
    void reportsExactLongCourseDeficits() {
        var parsed = new LearningPackageResponseParser().parse("""
            {"title":"课程学习资料","summary":"简短总结","keyPoints":["一点"],
             "glossary":[{"term":"Spring Boot","definition":"框架"}],
             "qa":[{"question":"什么是框架？","answer":"课程中的框架。"}]}
            """, "zh-CN");

        LearningPackageQualityReport report = LearningPackageQualityValidator.validate(parsed, LONG, "zh-CN");

        assertThat(report.valid()).isFalse();
        assertThat(report.promptText())
            .contains("summary has", "keyPoints has 1", "glossary has 1", "qa has 1");
    }

    @Test
    void excerptsCoverDistributedEvidenceWithoutImpersonatingAModelPackage() {
        String evidence = IntStream.range(0, 36)
            .mapToObj(index -> "课程证据片段" + index + "讲解 Spring Boot、Docker、HTTP 和微服务组件之间的关系。")
            .reduce("", (left, right) -> left + right);

        var parsed = LearningPackageFallbackFactory.build(evidence, "zh-CN", LONG);
        LearningPackageQualityReport report = LearningPackageQualityValidator.validate(parsed, LONG, "zh-CN");

        assertThat(report.valid()).isFalse();
        assertThat(report.promptText()).contains("glossary", "qa");
        assertThat(parsed.title()).contains("课程摘录", "未通过校验");
        assertThat(parsed.glossaryJson()).isEqualTo("[]");
        assertThat(parsed.qaJson()).isEqualTo("[]");
        assertThat(parsed.summary()).contains("课程证据片段0").contains("课程证据片段35");
    }

    @Test
    void excludesIntroductionsFromExcerptsAndDoesNotPadMissingTerms() {
        var excerpts = LearningPackageFallbackFactory.build(
            "大家好。我是 Ada Lee。两个有序序列可以逐项归并。如果左边更小，就先移走左边的元素。感谢观看！", "zh-CN", LONG);
        assertThat(excerpts.summary()).contains("逐项归并", "左边更小").doesNotContain("Ada", "感谢", "大家好");
        assertThat(excerpts.keyPointsJson()).doesNotContain("Ada", "感谢", "大家好");
        assertThat(excerpts.glossaryJson()).isEqualTo("[]");
    }

    @Test
    void parserUsesTargetAwareChineseDefaultsForAllChineseVariants() {
        LearningPackageResponseParser parser = new LearningPackageResponseParser();

        assertThat(parser.parse("{}", "zh").title()).isEqualTo("课程学习资料");
        assertThat(parser.parse("{}", "zh-CN").title()).isEqualTo("课程学习资料");
        assertThat(parser.parse("{}", "zh-TW").title()).isEqualTo("课程学习资料");
        assertThat(parser.parse("{}", "en").title()).isEqualTo("Learning Package");
    }

    @Test
    void fallbackKeepsDistinctExcerptsWithinReadingBudget() throws Exception {
        String evidence = IntStream.range(0, 16)
            .mapToObj(index -> index % 2 == 0
                ? "Spring Boot module " + index + " explains Docker routing and HTTP contracts."
                : "spring boot module " + index + " compares docker routing with http clients.")
            .collect(java.util.stream.Collectors.joining(" "));

        var parsed = LearningPackageFallbackFactory.build(evidence, "en", LONG);
        List<KeyPointItem> keyPoints = new ObjectMapper().readValue(
            parsed.keyPointsJson(), new TypeReference<List<KeyPointItem>>() { }
        );

        assertThat(parsed.glossaryJson()).isEqualTo("[]");
        assertThat(parsed.summary()).isNotEmpty().hasSizeLessThanOrEqualTo(LONG.summaryMax());
        assertThat(keyPoints).hasSize(LONG.keyPointsMax());
        assertThat(keyPoints).extracting(KeyPointItem::text).doesNotHaveDuplicates();
    }
}
