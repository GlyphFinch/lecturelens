import { round3Enabled } from "./api/round3Demo";
import { recruiterDemoEnabled } from "./recruiterDemo";

// The isolated lesson creates a visitor on /tasks. Only the separately configured
// public sample may offer the shared-account login at /demo.
export const entry = round3Enabled
  ? { to: "/tasks", label: "体验二分查找课" }
  : recruiterDemoEnabled
    ? { to: "/demo", label: "体验公开课" }
    : { to: "/register", label: "创建账号" };
