package com.example.courselingo.task.service;

import com.example.courselingo.task.dto.TaskDetailResponse;
import com.example.courselingo.task.dto.TaskListQuery;
import com.example.courselingo.task.dto.TaskListResponse;

public interface TaskQueryService {

    int MAX_PAGE_SIZE = 100;

    TaskListResponse list(TaskListQuery query, String authorizationHeader);

    TaskDetailResponse detail(String taskId, String authorizationHeader);
}
