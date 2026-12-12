// Page-lifetime navigation metadata only. Answers and feedback stay in their existing components.
export interface LearningTaskPosition {
  goal: string;
  question: string;
  questionIndex: number;
  totalQuestions: number;
  savedQuestions: number;
}

export type ExerciseStatus = "running" | "ready" | "approval" | "stopped" | "";
