import type { InjectionKey } from "vue";
import type { Citation } from "../../api/study";

export type EvidenceSeekContext = {
  evidenceId?: string | null; revision?: number | null; frameMs?: number;
  listenUntilMs?: number; speechCutsMs?: number[];
};

/** Use only after CourseSourceCard has resolved the exact image or excerpt. */
export function replayContext(citation: Citation, revision?: number): EvidenceSeekContext {
  const source = { evidenceId: citation.evidence_id, revision };
  return citation.source_type === "FRAME" ? { ...source, frameMs: citation.start_ms } : source;
}

// The initial citation lookup happens before the player's revision checks.
// Both phases must yield to a newer scrub, workspace change or source.
export const beginSourceReplay: InjectionKey<() => () => boolean> = Symbol("beginSourceReplay");

/** Shared by verified source cards mounted in the lesson player's workspaces. */
export const listenToSource: InjectionKey<{
  available: () => boolean;
  play: (taskId: string, milliseconds: number, context: EvidenceSeekContext) => void;
}> = Symbol("listenToSource");

/** Recheck the source epoch without changing saved learning state or starting a Run. */
export function createEvidenceSeekGuard(readRevision: (taskId: string) => Promise<number>, fail: (message: string) => void,
  prepareSource?: (taskId: string) => Promise<() => void>) {
  let generation = 0;
  return {
    cancel() { generation++; },
    async seek(taskId: string, context: EvidenceSeekContext | undefined, apply: () => void) {
      const current = ++generation;
      if (context) {
        if (!context.evidenceId || !Number.isSafeInteger(context.revision) || context.revision! < 0) {
          fail("这条证据缺少课程版本，暂不能定位。请重新核对课程来源；当前输入和作答仍保留。");
          return;
        }
        try {
          const revision = await readRevision(taskId);
          if (current !== generation) return;
          if (revision !== context.revision) {
            fail("课程资料已更新，旧证据暂不能定位。请使用更新后的课程重新核对；当前输入和作答仍保留。");
            return;
          }
          // A signed frame was just read at this revision. A silent frame has
          // no corresponding transcript to fetch or publish.
          if (prepareSource && context.frameMs === undefined) {
            const publish = await prepareSource(taskId);
            if (current !== generation) return;
            // Bracket the transcript read; never pair a current citation with an old cached result.
            const after = await readRevision(taskId);
            if (current !== generation) return;
            if (after !== context.revision) {
              fail("课程资料已更新，旧证据暂不能定位。请使用更新后的课程重新核对；当前输入和作答仍保留。");
              return;
            }
            publish();
          }
        } catch {
          if (current === generation) fail("无法核实课程证据，请重试或刷新课程。当前输入和作答仍保留。");
          return;
        }
      }
      if (current === generation) apply();
    },
  };
}
