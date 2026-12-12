package com.example.courselingo.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalStateException;

import org.junit.jupiter.api.Test;
import org.springframework.mock.env.MockEnvironment;

class DemoAiModeGuardTest {

    @Test
    void noMixedOrPublicLocalDelivery() {
        var env = new MockEnvironment().withProperty("courselingo.task.local-delivery", "true")
            .withProperty("courselingo.ai.asr.mock.enabled","true")
            .withProperty("courselingo.ai.llm.demo-mock.enabled","true")
            .withProperty("courselingo.task.runner.pipeline.enabled","true")
            .withProperty("spring.flyway.enabled","true");
        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(env));
        env.setProperty("server.address","127.0.0.1");
        DemoAiModeGuard.validate(env);
        env.setProperty("courselingo.mq.rocketmq.enabled","true");
        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(env));
    }

    @Test
    void acceptsExplicitLocalDemoMode() {
        MockEnvironment environment = new MockEnvironment()
            .withProperty("courselingo.ai.asr.mock.enabled", "true")
            .withProperty("courselingo.ai.llm.demo-mock.enabled", "true")
            .withProperty("courselingo.ai.asr.silicon-flow.enabled", "false")
            .withProperty("courselingo.ai.llm.openai-compatible.enabled", "false")
            .withProperty("courselingo.ai.llm.langchain4j.enabled", "false");

        DemoAiModeGuard.validate(environment);

        assertThat(DemoAiModeGuard.isDemoMode(environment)).isTrue();
    }

    @Test
    void rejectsMixedDemoAndRealAsr() {
        MockEnvironment environment = new MockEnvironment()
            .withProperty("courselingo.ai.asr.mock.enabled", "true")
            .withProperty("courselingo.ai.asr.silicon-flow.enabled", "true");

        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(environment))
            .withMessageContaining("Demo Mock ASR");
    }

    @Test
    void rejectsMixedDemoAndRealLlm() {
        MockEnvironment environment = new MockEnvironment()
            .withProperty("courselingo.ai.llm.demo-mock.enabled", "true")
            .withProperty("courselingo.ai.llm.openai-compatible.enabled", "true");

        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(environment))
            .withMessageContaining("Demo Mock LLM");
    }

    @Test
    void realAiModeDoesNotReportDemo() {
        MockEnvironment environment = new MockEnvironment()
            .withProperty("courselingo.ai.asr.mock.enabled", "false")
            .withProperty("courselingo.ai.llm.demo-mock.enabled", "false")
            .withProperty("courselingo.ai.asr.silicon-flow.enabled", "true")
            .withProperty("courselingo.ai.llm.openai-compatible.enabled", "true");

        DemoAiModeGuard.validate(environment);

        assertThat(DemoAiModeGuard.isDemoMode(environment)).isFalse();
    }
    @Test
    void rejectsMultipleRealProvidersAndIncompleteConsumerConfiguration() {
        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(new MockEnvironment()
            .withProperty("courselingo.ai.llm.openai-compatible.enabled","true")
            .withProperty("courselingo.ai.llm.langchain4j.enabled","true")));
        var consumer = new MockEnvironment().withProperty("courselingo.mq.rocketmq.enabled","true");
        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(consumer)).withMessageContaining("pipeline");
        consumer.withProperty("courselingo.task.runner.pipeline.enabled","true");
        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(consumer)).withMessageContaining("Flyway");
        consumer.withProperty("spring.flyway.enabled","true");
        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(consumer)).withMessageContaining("ASR");
        consumer.withProperty("courselingo.ai.asr.mock.enabled","true");
        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(consumer)).withMessageContaining("LLM");
        consumer.withProperty("courselingo.ai.llm.demo-mock.enabled","true");
        DemoAiModeGuard.validate(consumer);
    }

    @Test
    void acceptsBailianAsrWithTaskConsumer() {
        var environment = realAiTaskConsumer()
            .withProperty("courselingo.ai.asr.provider", "bailian");
        DemoAiModeGuard.validate(environment);
    }

    @Test
    void rejectsExplicitlyDisabledAsrWithTaskConsumer() {
        var environment = realAiTaskConsumer()
            .withProperty("courselingo.ai.asr.provider", "none")
            .withProperty("courselingo.ai.asr.silicon-flow.enabled", "true");
        assertThatIllegalStateException().isThrownBy(() -> DemoAiModeGuard.validate(environment))
            .withMessageContaining("ASR provider");
    }

    private MockEnvironment realAiTaskConsumer() {
        return new MockEnvironment()
            .withProperty("courselingo.mq.rocketmq.enabled", "true")
            .withProperty("courselingo.task.runner.pipeline.enabled", "true")
            .withProperty("spring.flyway.enabled", "true")
            .withProperty("courselingo.ai.llm.openai-compatible.enabled", "true");
    }
}
