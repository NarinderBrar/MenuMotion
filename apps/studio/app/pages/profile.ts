import { ApiError } from "../api.ts";

export function validateReviewerName(value: string): string | null {
  if (!value.trim()) {
    return "Enter a reviewer name.";
  }
  return null;
}

export function saveErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422) {
      return "Enter a name of 1–120 characters without line breaks or control characters.";
    }
    return "Could not save your profile. Try again.";
  }
  return "Could not save your profile. Check your connection and try again.";
}
