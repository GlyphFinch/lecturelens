package com.example.courselingo.media;

import java.nio.file.Path;

public interface MediaPlaybackService {

    /** Internal media operations must share the exact ownership and readiness checks of playback. */
    Path ownedTaskSource(String taskId, long ownerId);

    PlaybackTokenResponse requestUploadPlaybackToken(String authorizationHeader, String uploadId);

    PlaybackTokenResponse requestTaskPlaybackToken(String authorizationHeader, String taskId);

    MediaStreamResponse stream(String uploadId, String token, String rangeHeader);
}
