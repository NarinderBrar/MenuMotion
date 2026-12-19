import { useEffect, useId, useState, type FormEvent } from "react";
import { StudioScreen } from "../StudioScreen.tsx";
import { ProjectBar } from "../../workspace/components/StudioNav.tsx";
import { request } from "../api.ts";
import { saveErrorMessage, validateReviewerName } from "./profile.ts";
import "./profile.css";

export function ProfilePage() {
  const nameId = useId();
  const errorId = useId();

  const [reviewerName, setReviewerName] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [status, setStatus] = useState<{ message: string; isError: boolean }>({
    message: "Loading your profile…",
    isError: false,
  });

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const profile = await request<{ reviewer_name: string }>("/v1/profile");
        if (!cancelled) {
          setReviewerName(profile.reviewer_name);
          setLoaded(true);
          setStatus({ message: "Your profile is ready.", isError: false });
        }
      } catch {
        if (!cancelled) {
          setStatus({
            message:
              "Could not load your profile. Check that the local services are running, then reload this page.",
            isError: true,
          });
        }
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const error = validateReviewerName(reviewerName);
    if (error) {
      setValidationError(error);
      return;
    }
    setValidationError(null);
    setSaving(true);
    setStatus({ message: "Saving…", isError: false });
    try {
      const profile = await request<{ reviewer_name: string }>(
        "/v1/profile",
        "PUT",
        { reviewer_name: reviewerName },
      );
      setReviewerName(profile.reviewer_name);
      setStatus({ message: "Profile saved.", isError: false });
    } catch (err) {
      setStatus({ message: saveErrorMessage(err), isError: true });
    } finally {
      setSaving(false);
    }
  };

  return (
    <StudioScreen active="projects">
      <ProjectBar
        title="Your profile"
        meta="User settings · Reviewer identity"
      />
      <main className="page profile-main" id="main-content">
        <section className="profile-page stack">
          <p className="eyebrow">SETTINGS</p>
          <h1>Your profile</h1>
          <p className="intro">
            Choose the name you want attached to future reviews and approvals.
          </p>
          <form onSubmit={handleSubmit} className="profile-form stack">
            <label htmlFor={nameId}>Reviewer name</label>
            <input
              id={nameId}
              name="reviewer_name"
              type="text"
              autoComplete="name"
              maxLength={120}
              value={reviewerName}
              disabled={!loaded}
              aria-invalid={Boolean(validationError)}
              aria-describedby={validationError ? errorId : undefined}
              onChange={(event) => {
                setReviewerName(event.target.value);
                if (validationError) {
                  setValidationError(null);
                }
              }}
            />
            {validationError && (
              <p id={errorId} className="error">
                {validationError}
              </p>
            )}
            <button type="submit" disabled={!loaded || saving}>
              Save profile
            </button>
            <p role="status" className={status.isError ? "error" : "status"}>
              {status.message}
            </p>
          </form>
        </section>
      </main>
    </StudioScreen>
  );
}
