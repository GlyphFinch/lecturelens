package com.example.courselingo.upload.service;

import com.example.courselingo.upload.dto.CreateUploadSessionRequest;
import com.example.courselingo.upload.dto.CreateUploadSessionResponse;
import com.example.courselingo.upload.dto.PendingUploads;

public interface UploadSessionService {

    CreateUploadSessionResponse create(String authorizationHeader, CreateUploadSessionRequest request);

    PendingUploads pending(String authorizationHeader, int page);
}
