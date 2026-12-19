const project = new URLSearchParams(location.search).get("project");
const status = document.getElementById("intake-status");
const form = document.getElementById("intake-form");
const fields = document.getElementById("intake-fields");
const save = document.getElementById("save-intake");
const refresh = document.getElementById("refresh");
const issues = document.getElementById("issues");
let current;
let corrections;
let dirty = false;
let timer;

async function api(method = "GET", body) {
  const response = await fetch(`/v1/projects/${project}/intake`, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-MenuMotion-Local-Request": "1",
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Check the input and try again.",
    );
  return data;
}
function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}
function changeFor(id) {
  return (corrections.sources[id] ||= {});
}
function field(parent, id, title, input) {
  input.id = id;
  const label = element("label", title);
  label.htmlFor = id;
  parent.append(label, input);
  return input;
}
function select(parent, id, title, options, value, onChange) {
  const input = element("select");
  for (const [key, label] of options) {
    const option = element("option", label);
    option.value = key;
    input.append(option);
  }
  input.value = value || "";
  input.addEventListener("change", () => {
    dirty = true;
    onChange(input.value);
  });
  return field(parent, id, title, input);
}
function render(data) {
  current = data;
  corrections = structuredClone(data.corrections);
  corrections.sources ||= {};
  dirty = false;
  const report = data.report;
  const frozen = data.status === "frozen";
  status.textContent = frozen
    ? `Intake frozen. ${data.planning_request?.message || "Evidence and planning queued."}`
    : data.status === "needs_input"
      ? "Review the issues below and save your corrections."
      : "Files are being checked and parsed. Local workers must be running. You can refresh to check progress.";
  const failed = data.jobs?.find((job) =>
    ["failed", "cancelled"].includes(job.status),
  );
  if (failed && !frozen)
    status.textContent =
      "Processing stopped: " +
      (failed.error || failed.status) +
      ". Check the upload and start a new project with corrected files.";
  issues.replaceChildren();
  for (const issue of report.issues || []) {
    const row = element("li");
    const link = element(
      "a",
      `${issue.blocking ? "Required" : "Warning"}: ${issue.message}`,
    );
    link.href = "#" + encodeURIComponent(issue.field);
    // Section fields use stable names; source fields use the report's UUID and column.
    link.addEventListener("click", (event) => {
      event.preventDefault();
      const target = document.getElementById(issue.field);
      if (target?.tagName === "DETAILS") target.open = true;
      target?.scrollIntoView({ block: "center" });
      target?.focus();
    });
    row.append(link);
    issues.append(row);
  }
  form.hidden = !report.files;
  fields.disabled = frozen;
  save.hidden = frozen;
  save.disabled = false;
  document.getElementById("instructions").hidden = !(report.issues || []).some(
    (issue) =>
      ["missing_instructions", "multiple_instructions"].includes(issue.code),
  );
  if (report.files) {
    document.getElementById("metadata").textContent =
      `Audience: ${report.video.audience}. Target: ${report.video.target_duration_s} seconds. Lab: ${report.video.include_lab ? "included" : "excluded"}.`;
    for (const name of ["video", "lab"]) {
      const input = document.getElementById(name);
      input.value = report.instructions[name];
      input.oninput = () => {
        dirty = true;
        corrections[name] = input.value;
      };
    }
    const sources = document.getElementById("sources");
    sources.replaceChildren();
    for (const file of report.files) {
      const id = file.source_id;
      const section = element("section");
      section.className = "intake-source";
      section.append(element("h2", file.path));
      const provenance = element("details");
      provenance.append(
        element("summary", "Source provenance"),
        element("p", `${file.sha256} · parser profile ${file.profile_id}`),
      );
      section.append(provenance);
      const roles =
        file.kind === "pdf"
          ? [
              ["manuscript", "Manuscript"],
              ["supporting_text", "Supporting document"],
            ]
          : file.kind === "text"
            ? [
                ["instructions", "Instructions"],
                ["background_references", "Background references"],
                ["supporting_text", "Supporting text"],
              ]
            : [
                [
                  file.role,
                  file.role
                    ? file.role[0].toUpperCase() +
                      file.role.slice(1).replaceAll("_", " ")
                    : "Unclassified",
                ],
              ];
      const roleInput = select(
        section,
        `sources/${id}/role`,
        "File role",
        [["", "Choose role"], ...roles],
        file.role,
        (value) => {
          changeFor(id).role = value || null;
        },
      );
      const suggestion = file.role_suggestion;
      if (suggestion?.status === "suggested") {
        section.append(
          element(
            "p",
            `Suggested role: ${suggestion.role}. ${suggestion.reason}`,
          ),
        );
        const decision = element("p");
        const updateDecision = (accepted) => {
          dirty = true;
          changeFor(id).role_suggestion_decision = accepted
            ? "accepted"
            : "rejected";
          changeFor(id).role = accepted ? suggestion.role : null;
          roleInput.value = accepted ? suggestion.role : "";
          roleInput.disabled = accepted;
          decision.textContent = accepted
            ? "Suggestion accepted. Save corrections to confirm."
            : "Suggestion rejected. Choose a role and save corrections.";
        };
        for (const [title, accepted] of [
          ["Accept suggestion", true],
          ["Reject suggestion", false],
        ]) {
          const button = element("button", title);
          button.type = "button";
          button.addEventListener("click", () => updateDecision(accepted));
          section.append(button);
        }
        roleInput.disabled =
          changeFor(id).role_suggestion_decision !== "rejected";
        section.append(decision);
      } else if (suggestion?.message) {
        section.append(element("p", suggestion.message));
      }
      if (["dataset", "figure"].includes(file.role)) {
        select(
          section,
          `sources/${id}/evidence_label`,
          "Evidence type",
          [
            ["", "Choose evidence type"],
            ["model_output", "Model output"],
            ["illustration", "Illustration"],
          ],
          file.evidence_label,
          (value) => {
            changeFor(id).evidence_label = value || null;
          },
        );
      }
      if (file.row_count !== null)
        section.append(element("p", `${file.row_count} data rows`));
      for (const [column, stats] of Object.entries(file.columns)) {
        const input = element("input");
        input.type = "text";
        input.maxLength = 100;
        input.value = stats.unit || "";
        input.disabled = stats.type !== "DOUBLE";
        input.addEventListener("input", () => {
          dirty = true;
          (changeFor(id).units ||= {})[column] = input.value;
        });
        field(
          section,
          `sources/${id}/units/${column}`,
          `${column} · ${stats.type} · nulls ${stats.null_count} · range ${stats.min ?? "—"} to ${stats.max ?? "—"} · unit (1 = dimensionless)`,
          input,
        );
      }
      if (file.parser_issues?.length) {
        const diagnostics = element("details");
        diagnostics.id = `sources/${id}/diagnostics`;
        diagnostics.tabIndex = -1;
        diagnostics.append(
          element("summary", "Original parser diagnostics"),
          element("pre", JSON.stringify(file.parser_issues, null, 2)),
        );
        section.append(diagnostics);
      }
      if (file.sample_rows?.length) {
        const details = element("details");
        details.append(
          element("summary", "Preview source rows"),
          element("pre", JSON.stringify(file.sample_rows, null, 2)),
        );
        section.append(details);
      }
      if (file.transcript !== null) {
        const input = element("textarea");
        input.rows = 8;
        input.maxLength = 100000;
        input.value = file.transcript;
        input.addEventListener("input", () => {
          dirty = true;
          changeFor(id).transcript = input.value;
        });
        field(
          section,
          `sources/${id}/transcript`,
          "Transcript (automatic timestamps remain in parser evidence)",
          input,
        );
        const reviewed = element("input");
        reviewed.type = "checkbox";
        reviewed.checked = file.transcript_reviewed;
        reviewed.addEventListener("change", () => {
          dirty = true;
          changeFor(id).transcript_reviewed = reviewed.checked;
        });
        const label = element("label");
        label.className = "check";
        label.append(
          reviewed,
          document.createTextNode("I have reviewed this transcript."),
        );
        section.append(label);
      }
      sources.append(section);
    }
  }
  clearTimeout(timer);
  if (
    (["ingesting", "parsing"].includes(data.status) ||
      (frozen &&
        ["queued", "running"].includes(data.planning_request?.status)) ||
      report.files?.some((file) => !file.role && !file.role_suggestion)) &&
    !failed
  )
    timer = setTimeout(() => void load(), 4000);
}
async function load() {
  if (dirty) {
    status.textContent =
      "You have unsaved corrections. Save them or reload the page to discard them.";
    return;
  }
  try {
    render(await api());
  } catch (error) {
    status.textContent = error.message;
  }
}
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  save.disabled = true;
  try {
    render(await api("PATCH", { revision: current.revision, corrections }));
  } catch (error) {
    status.textContent = error.message;
    save.disabled = false;
  }
});
refresh.addEventListener("click", () => void load());
if (project && /^[0-9a-f-]{36}$/i.test(project)) void load();
else status.textContent = "Open intake from a verified project upload.";
