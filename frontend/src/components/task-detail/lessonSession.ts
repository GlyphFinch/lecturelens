// Keep unfinished answers per tab. Neither answers nor request keys belong in a URL.
const prefix = "lecturelens.lesson.v1:";
export function lessonKey(user: number | undefined, task: string, ...parts: (string | number | undefined)[]) {
  if (!user || !Number.isSafeInteger(user) || user < 1 || !task || parts.some(x => x === undefined || x === "")) return "";
  return prefix + JSON.stringify([user, task, ...parts]);
}
export function readLesson(key: string) {
  try { return key ? JSON.parse(sessionStorage.getItem(key) ?? "null") : null; }
  catch { return null; }
}
export function writeLesson(key: string, value: unknown) {
  if (!key) return false;
  try {
    if (value == null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch { return false; }
}
export function clearLessonSession() {
  try {
    for (const key of Object.keys(sessionStorage)) if (key.startsWith(prefix)) sessionStorage.removeItem(key);
  } catch { /* Storage unavailable. */ }
}

export function pendingAttempt(user: number, task: string, revision: number) {
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (!key.startsWith(prefix)) continue;
      const [account, course, kind, epoch, session, run, artifact, index] = JSON.parse(key.slice(prefix.length));
      if (account === user && course === task && epoch === revision && kind === "answer" &&
          [session, run, artifact].every(id => typeof id === "string" && id) && Number.isSafeInteger(index) &&
          index >= 0 && readLesson(key)?.pending?.key) {
        return { session, run, artifact, index };
      }
    }
  } catch { /* A missing or unreadable draft must not block course entry. */ }
}
