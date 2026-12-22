package com.example.courselingo.ai.asr;

import com.example.courselingo.common.error.ErrorCode;
import com.example.courselingo.common.exception.BusinessException;
import com.example.courselingo.systemmodel.SystemModelExecutionRef;
import org.springframework.context.annotation.Conditional;
import org.springframework.stereotype.Component;

/** TranscribeAudioStep tries the embedded track first. Reject any fallback before chunking. */
@Component
@Conditional(AsrProviderSelection.Embedded.class)
public final class EmbeddedOnlyProvider implements SpeechToTextProvider {
    @Override
    public String providerName() {
        return "embedded";
    }

    @Override
    public SpeechToTextProvider forExecution(SystemModelExecutionRef execution) {
        throw unavailable();
    }

    @Override
    public SpeechToTextResult transcribe(SpeechToTextRequest request) {
        throw unavailable();
    }

    private static BusinessException unavailable() {
        return new BusinessException(ErrorCode.MEDIA_INPUT_INVALID, "Audio transcription is disabled in embedded-only mode");
    }
}
