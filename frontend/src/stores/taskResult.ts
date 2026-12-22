import { defineStore } from "pinia";
import { fetchTaskResult, toReadableTaskResultError } from "../api/result";
import type { TaskResultResponse } from "../types/result";

interface TaskResultState {
  taskId: string;
  result: TaskResultResponse | null;
  loading: boolean;
  errorMessage: string;
  requestVersion: number;
}

export const useTaskResultStore = defineStore("taskResult", {
  state: (): TaskResultState => ({
    taskId: "",
    result: null,
    loading: false,
    errorMessage: "",
    requestVersion: 0,
  }),

  getters: {
    hasAnyResult: (state) => {
      const result = state.result;
      return Boolean(
        result &&
          (result.subtitles.length > 0 ||
            result.translations.length > 0 ||
            result.learningPackage ||
            result.artifacts.length > 0 ||
            result.keyframes.length > 0 ||
            result.aiCallRecords.length > 0),
      );
    },
  },

  actions: {
    async load(taskId: string, options?: { keepVisible: boolean }) {
      const normalizedTaskId = taskId.trim();
      this.requestVersion += 1;
      const currentVersion = this.requestVersion;
      if (!options?.keepVisible || normalizedTaskId !== this.taskId) this.result = null;
      this.taskId = normalizedTaskId;
      this.errorMessage = "";

      if (!normalizedTaskId) {
        this.loading = false;
        return;
      }

      this.loading = true;
      try {
        const result = await fetchTaskResult(normalizedTaskId);
        if (this.isStale(currentVersion)) {
          return;
        }
        if (result && result.taskId !== normalizedTaskId) throw new Error("Course source mismatch");
        this.result = result;
      } catch (error) {
        if (this.isStale(currentVersion)) {
          return;
        }
        this.errorMessage = toReadableTaskResultError(error);
      } finally {
        if (!this.isStale(currentVersion)) {
          this.loading = false;
        }
      }
    },

    /**
     * Background refresh for a course that is already learnable: keeps the current result on screen
     * (no empty flash, reading position kept) and ignores transient failures.
     */
    async refresh(taskId: string) {
      const normalizedTaskId = taskId.trim();
      if (!normalizedTaskId || this.taskId !== normalizedTaskId || this.loading) return;
      this.requestVersion += 1;
      const currentVersion = this.requestVersion;
      try {
        const result = await fetchTaskResult(normalizedTaskId);
        if (!this.isStale(currentVersion) && result?.taskId === normalizedTaskId) {
          this.result = result;
          this.errorMessage = "";
        }
      } catch {
        // The next stage change or completion reloads again.
      }
    },

    acceptVerified(taskId: string, result: TaskResultResponse) {
      if (this.taskId !== taskId || result.taskId !== taskId) return;
      // Supersede older result loads that could otherwise replace the verified snapshot.
      this.requestVersion += 1;
      this.result = result;
      this.loading = false;
      this.errorMessage = "";
    },

    clear() {
      this.requestVersion += 1;
      this.taskId = "";
      this.result = null;
      this.loading = false;
      this.errorMessage = "";
    },

    isStale(version: number): boolean {
      return version !== this.requestVersion;
    },
  },
});
