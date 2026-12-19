const form = document.getElementById("profile");
const name = document.getElementById("reviewer-name");
const button = form.querySelector("button");
const status = document.getElementById("status");

async function loadProfile() {
  try {
    const response = await fetch("/v1/profile", { cache: "no-store" });
    if (!response.ok) throw new Error("Could not load profile");
    const profile = await response.json();
    name.value = profile.reviewer_name;
    name.disabled = false;
    button.disabled = false;
    status.textContent = "Your profile is ready.";
  } catch {
    status.textContent =
      "Could not load your profile. Check that the local services are running, then reload this page.";
  }
}

name.addEventListener("input", () => name.setCustomValidity(""));
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!name.value.trim()) {
    name.setCustomValidity("Enter a reviewer name.");
    name.reportValidity();
    return;
  }
  button.disabled = true;
  status.textContent = "Saving…";
  try {
    const response = await fetch("/v1/profile", {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        "X-MenuMotion-Local-Request": "1",
      },
      body: JSON.stringify({ reviewer_name: name.value }),
    });
    if (!response.ok) {
      status.textContent =
        response.status === 422
          ? "Enter a name of 1–120 characters without line breaks or control characters."
          : "Could not save your profile. Try again.";
      return;
    }
    const profile = await response.json();
    name.value = profile.reviewer_name;
    status.textContent = "Profile saved.";
  } catch {
    status.textContent =
      "Could not save your profile. Check your connection and try again.";
  } finally {
    button.disabled = false;
  }
});

void loadProfile();
