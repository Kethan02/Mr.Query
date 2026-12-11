const byId = (id) => document.getElementById(id);
const STORAGE_KEY = "text2sql-last-workspace";
const screens = ["resume", "upload", "review", "query"];
const workflowSteps = ["upload", "review", "query"];
const MAX_CSV_FILES = 3;
const MAX_CSV_BYTES = 5 * 1024 * 1024;
const MAX_DOC_BYTES = 64000;
const MAX_DOC_CHARS = 16000;
const demoMap = new Map();
const selectedFiles = [];
const selectedDocumentation = [];
let key = readKey();
let workspace = null;
let busy = false;
let currentScreen;

function readKey() {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function saveKey(value) {
  key = value;
  try {
    if (value) localStorage.setItem(STORAGE_KEY, value);
    else localStorage.removeItem(STORAGE_KEY);
  } catch {
    // The current page can still use the key if browser storage is unavailable.
  }
}

function element(tag, text = "", className = "") {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(label, action, disabled = false) {
  const node = element("button", label, "secondary");
  node.type = "button";
  node.disabled = disabled;
  node.addEventListener("click", action);
  return node;
}

function show(screen) {
  const previous = currentScreen;
  currentScreen = screen;
  for (const id of screens) byId(id).hidden = id !== screen;
  const inWorkspace = screen === "review" || screen === "query";
  const editingContext = screen === "review" && workspace.status === "ready";
  byId("workspace-label").textContent = inWorkspace ? workspace.name : "";
  byId("switch-workspace").hidden = !inWorkspace || editingContext;
  const activeStep = workflowSteps.indexOf(editingContext ? "query" : screen);
  byId("workflow").hidden = activeStep === -1;
  document.querySelectorAll("[data-step]").forEach((step, index) => {
    const complete = index < activeStep;
    step.dataset.state = complete ? "done" : "pending";
    step.querySelector(".step-number").textContent = complete ? "✓" : String(index + 1);
    if (index === activeStep) step.setAttribute("aria-current", "step");
    else step.removeAttribute("aria-current");
  });
  if (previous && previous !== screen) {
    window.scrollTo({ top: 0, behavior: "auto" });
    const heading = byId(screen).querySelector("h1");
    if (heading) {
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
  }
}

function status(message = "", error = false) {
  byId("status").hidden = !message;
  byId("status").textContent = message;
  byId("status").classList.toggle("error", error);
}

function requestError(code, output) {
  const detail = Array.isArray(output?.detail)
    ? output.detail.map((item) => item.msg).join(" ")
    : output?.detail;
  const error = new Error(detail || "Request failed. Try again.");
  error.status = code;
  return error;
}

async function request(path, { method = "GET", data, useKey = false } = {}) {
  const headers = {};
  if (useKey && key) headers["X-Workspace-Key"] = key;
  if (data !== undefined) headers["Content-Type"] = "application/json";
  const body = data === undefined ? undefined : JSON.stringify(data);
  const response = await fetch(path, { method, headers, body });
  if (response.status === 204) return null;
  const output = await response.json().catch(() => ({}));
  if (!response.ok) throw requestError(response.status, output);
  return output;
}

async function run(message, task, trigger) {
  if (busy) return;
  busy = true;
  if (trigger) trigger.disabled = true;
  status(message);
  try {
    await task();
  } catch (error) {
    status(error.message || "Something went wrong.", true);
  } finally {
    if (trigger) trigger.disabled = false;
    busy = false;
  }
}

async function loadDemos() {
  const container = byId("demos");
  try {
    for (const demo of await request("/api/demos")) {
      demoMap.set(demo.name, demo);
      const card = element("section", "", "demo");
      card.append(element("h3", demo.name), element("p", demo.description));
      if (demo.download_url) {
        if (demo.available) {
          const link = element("a", "Download example files (ZIP)", "demo-download");
          link.href = demo.download_url;
          card.append(link);
        } else {
          card.append(element("small", "Example files not prepared"));
        }
        container.append(card);
        continue;
      }
      const open = button(demo.available ? "Use this dataset" : "Sample not prepared", () => {
        run("Creating a glossary for " + demo.name + "…", async () => {
          const result = await request("/api/demos/" + demo.id, { method: "POST" });
          saveKey(result.key);
          showWorkspace(result);
        }, open);
      }, !demo.available);
      card.append(open);
      container.append(card);
    }
    if (workspace?.status === "ready") renderSuggestions();
  } catch {
    container.append(element("p", "Public samples are unavailable. You can still upload CSVs."));
  }
}

function showFileError(errorId, message = "") {
  const error = byId(errorId);
  error.textContent = message;
  error.hidden = !message;
}

function fileSize(bytes) {
  if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + " MiB";
  return Math.max(1, Math.ceil(bytes / 1024)) + " KiB";
}

function renderFileList(files, listId, browseId, errorId) {
  const list = byId(listId);
  list.hidden = files.length === 0;
  list.replaceChildren(...files.map((file, index) => {
    const row = element("li", "", "file-row");
    const kind = element("span", file.name.split(".").at(-1).toUpperCase(), "file-kind");
    kind.setAttribute("aria-hidden", "true");
    const info = element("div", "", "file-info");
    info.append(element("p", file.name, "file-name"), element("p", fileSize(file.size), "helper"));
    const remove = button("Remove", () => {
      if (busy) return;
      files.splice(index, 1);
      showFileError(errorId);
      renderSelectedFiles();
      (list.children[index]?.querySelector("button") || byId(browseId)).focus();
    }, busy);
    remove.className = "text-button";
    remove.setAttribute("aria-label", "Remove " + file.name);
    row.append(kind, info, remove);
    return row;
  }));
}

function renderSelectedFiles() {
  renderFileList(selectedFiles, "selected-files", "browse-files", "file-error");
  renderFileList(selectedDocumentation, "selected-doc-files", "browse-doc-files", "doc-file-error");
  const count = selectedFiles.length;
  byId("file-summary").textContent = count
    ? count + (count === 1 ? " CSV selected" : " CSVs selected")
    : "Choose a CSV to continue.";
  byId("upload-submit").disabled = !count || busy;
}

function addFiles(files) {
  if (busy) return;
  const errors = [];
  for (const file of files) {
    if (!/\.csv$/i.test(file.name) || file.name.length > 120) {
      errors.push("Choose CSV files with names no longer than 120 characters.");
    } else if (!file.size || file.size > MAX_CSV_BYTES) {
      errors.push(file.name + " must contain data and be 5 MiB or smaller.");
    } else if (selectedFiles.some((current) => current.name.toLowerCase() === file.name.toLowerCase())) {
      errors.push(file.name + " is already selected.");
    } else if (selectedFiles.length >= MAX_CSV_FILES) {
      errors.push("You can add up to three CSVs. Remove a file to add another.");
    } else {
      selectedFiles.push(file);
    }
  }
  showFileError("file-error", [...new Set(errors)].join(" "));
  renderSelectedFiles();
}

function addDocumentationFiles(files) {
  if (busy) return;
  const errors = [];
  let totalBytes = selectedDocumentation.reduce((total, file) => total + file.size, 0);
  for (const file of files) {
    if (!/\.(txt|md)$/i.test(file.name)) {
      errors.push("Choose text (.txt) or Markdown (.md) files for documentation.");
    } else if (selectedDocumentation.some((current) => current.name.toLowerCase() === file.name.toLowerCase())) {
      errors.push(file.name + " is already selected.");
    } else if (totalBytes + file.size > MAX_DOC_BYTES) {
      errors.push("Keep documentation files to 64 KB total.");
    } else {
      selectedDocumentation.push(file);
      totalBytes += file.size;
    }
  }
  showFileError("doc-file-error", [...new Set(errors)].join(" "));
  renderSelectedFiles();
}

function isFileDrag(event) {
  return Array.from(event.dataTransfer?.types || []).includes("Files");
}

function connectDropZone(zoneId, browseId, inputId, add) {
  const dropZone = byId(zoneId);
  const input = byId(inputId);
  byId(browseId).addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    add(input.files);
    input.value = "";
  });
  dropZone.addEventListener("dragover", (event) => {
    if (!isFileDrag(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = busy ? "none" : "copy";
    if (!busy) dropZone.dataset.drag = "true";
  });
  dropZone.addEventListener("dragleave", (event) => {
    if (!(event.relatedTarget instanceof Node) || !dropZone.contains(event.relatedTarget)) {
      delete dropZone.dataset.drag;
    }
  });
  dropZone.addEventListener("drop", (event) => {
    if (!isFileDrag(event)) return;
    event.preventDefault();
    delete dropZone.dataset.drag;
    add(event.dataTransfer.files);
  });
}

connectDropZone("drop-zone", "browse-files", "files", addFiles);
connectDropZone("doc-drop-zone", "browse-doc-files", "doc-file", addDocumentationFiles);

// Keep an accidental drop outside the upload area from navigating away.
for (const type of ["dragover", "drop"]) {
  window.addEventListener(type, (event) => {
    if (isFileDrag(event)) event.preventDefault();
  });
}

function uploadProgress(phase, percent) {
  const panel = byId("upload-progress");
  const appeared = panel.hidden;
  panel.hidden = false;
  if (byId("upload-phase").textContent !== phase) byId("upload-phase").textContent = phase;
  if (percent === undefined) byId("upload-bar").removeAttribute("value");
  else byId("upload-bar").value = percent;
  byId("upload-percent").textContent = percent === undefined ? "" : percent + "%";
  byId("upload-detail").textContent = phase === "Preparing your workspace"
    ? "Reading your tables and drafting glossary entries."
    : "Sending your files to the workspace.";
  if (appeared) panel.scrollIntoView({ block: "nearest" });
}

function uploadWorkspace(form) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/workspace");
    xhr.responseType = "json";
    xhr.timeout = 240000;
    xhr.upload.addEventListener("progress", (event) => {
      const percent = event.lengthComputable ? Math.floor(100 * event.loaded / event.total) : undefined;
      uploadProgress("Uploading files", percent);
    });
    xhr.upload.addEventListener("load", () => uploadProgress("Preparing your workspace"));
    xhr.addEventListener("load", () => {
      if (xhr.status >= 200 && xhr.status < 300 && xhr.response) resolve(xhr.response);
      else reject(requestError(xhr.status, xhr.response));
    });
    xhr.addEventListener("error", () => reject(new Error("The connection dropped. Try uploading again.")));
    xhr.addEventListener("timeout", () => reject(new Error("Workspace setup took too long. Try a smaller file.")));
    xhr.send(form);
  });
}

byId("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy || selectedFiles.length === 0) return;
  const formElement = event.target;
  const controls = ["browse-files", "files", "name", "documentation", "browse-doc-files", "doc-file"].map(byId);
  showFileError("file-error");
  showFileError("doc-file-error");
  for (const control of controls) control.disabled = true;
  await run("", async () => {
    renderSelectedFiles();
    const form = new FormData();
    for (const file of selectedFiles) form.append("files", file);
    form.set("name", byId("name").value);
    const docTexts = await Promise.all(selectedDocumentation.map((file) => file.text()));
    const documentation = [...docTexts, byId("documentation").value]
      .filter((part) => part.trim())
      .join("\n\n");
    if (documentation.length > MAX_DOC_CHARS) {
      throw new Error("Keep the combined documentation to 16,000 characters.");
    }
    form.set("documentation", documentation);
    uploadProgress("Uploading files", 0);
    const result = await uploadWorkspace(form);
    saveKey(result.key);
    formElement.reset();
    selectedFiles.length = 0;
    selectedDocumentation.length = 0;
    byId("documentation-options").open = false;
    showWorkspace(result);
  }, event.submitter);
  byId("upload-progress").hidden = true;
  for (const control of controls) control.disabled = false;
  renderSelectedFiles();
});

byId("switch-workspace").addEventListener("click", () => {
  if (!busy) {
    status();
    show("resume");
  }
});

byId("resume-button").addEventListener("click", (event) => {
  run("Opening the saved workspace…", async () => {
    try {
      showWorkspace(await request("/api/workspace", { useKey: true }));
    } catch (error) {
      if (error.status !== 404) throw error;
      saveKey(null);
      workspace = null;
      show("upload");
      status("The saved workspace is no longer available. You can upload your files again.");
    }
  }, event.currentTarget);
});

byId("delete-button").addEventListener("click", (event) => {
  run("Deleting the saved workspace…", async () => {
    await request("/api/workspace", { method: "DELETE", useKey: true });
    saveKey(null);
    workspace = null;
    byId("history").replaceChildren();
    show("upload");
    status("The saved workspace was deleted.");
  }, event.currentTarget);
});

function showWorkspace(result) {
  workspace = result.workspace;
  if (workspace.status === "draft") {
    renderReview();
    show("review");
    status(workspace.setup_message);
    return;
  }
  const history = byId("history");
  const turns = [...(result.history || [])].reverse();
  history.replaceChildren(...turns.map((turn, index) => renderTurn(turn, index === 0)));
  byId("query-empty").hidden = turns.length > 0;
  byId("query-schema").replaceChildren(...schemaCards(workspace.tables));
  renderSuggestions();
  show("query");
  status();
}

function check(label, checked) {
  const wrapper = element("label", "", "check");
  const input = element("input");
  input.type = "checkbox";
  input.checked = checked;
  wrapper.append(input, document.createTextNode(label));
  return { wrapper, input };
}

function schemaCards(tables) {
  return tables.map((table) => {
    const card = element("details");
    card.append(element("summary", table.name + " · " + table.rows.toLocaleString() + " rows"));
    const columns = element("ul");
    for (const column of table.columns) columns.append(element("li", column.name + " · " + column.type));
    card.append(columns);
    return card;
  });
}

function renderReview() {
  const editing = workspace.status === "ready";
  byId("review-title").textContent = editing ? "Edit workspace context" : "Review your workspace";
  byId("review-intro").textContent = editing
    ? "Add or revise definitions for future questions."
    : "Confirm how your tables connect and check the definitions the assistant will use.";
  byId("save-review").textContent = editing ? "Save changes" : "Create assistant";
  byId("cancel-context-edit").hidden = !editing;
  byId("schema").replaceChildren(...schemaCards(workspace.tables));
  const sources = {
    inferred: "Inferred description", confirmed: "Confirmed definition", provided: "Provided documentation",
  };
  const notes = workspace.notes.map((note) => {
    const item = element("div", "", "note");
    item.dataset.id = note.id;
    const header = element("div", "", "review-actions note-header");
    const source = element("p", sources[note.source], "meta");
    const preview = element("p", note.text, "note-preview");
    const text = element("textarea");
    text.id = "edit-note-" + note.id;
    text.value = note.text;
    text.maxLength = 1600;
    text.rows = 4;
    text.hidden = true;
    text.setAttribute("aria-label", "Glossary entry " + note.id);
    const edit = button("Edit", () => {
      const editing = text.hidden;
      preview.textContent = text.value;
      preview.hidden = editing;
      text.hidden = !editing;
      edit.textContent = editing ? "Done" : "Edit";
      edit.setAttribute("aria-expanded", String(editing));
      if (editing) text.focus();
    });
    edit.className = "text-button";
    edit.setAttribute("aria-controls", text.id);
    edit.setAttribute("aria-expanded", "false");
    header.append(source, edit);
    const actions = element("div", "", "review-actions");
    const included = check("Include in glossary", true);
    included.input.className = "include";
    actions.append(included.wrapper);
    if (note.source === "inferred") {
      const verified = check("Mark as confirmed", false);
      verified.input.className = "confirm";
      actions.append(verified.wrapper);
    }
    item.append(header, preview, text, actions);
    return item;
  });
  const notesList = byId("notes");
  notesList.replaceChildren(...notes);
  const newNotesField = byId("additional-definitions");
  if (editing) notesList.before(newNotesField);
  else notesList.after(newNotesField);
  byId("joins").replaceChildren();
  if (!editing) for (const join of workspace.joins) addJoin(join);
  byId("relationship-panel").hidden = editing || workspace.tables.length < 2;
  byId("new-notes").value = "";
}

function columnSelect(tableName, columnName, label) {
  const select = element("select");
  select.setAttribute("aria-label", label);
  const placeholder = element("option", "Choose a table column");
  placeholder.value = "";
  select.append(placeholder);
  for (const table of workspace.tables) {
    const group = element("optgroup");
    group.label = table.name;
    for (const column of table.columns) {
      const option = element("option", table.name + "." + column.name);
      option.value = JSON.stringify([table.name, column.name]);
      option.selected = table.name === tableName && column.name === columnName;
      group.append(option);
    }
    select.append(group);
  }
  return select;
}

function addJoin(join = null) {
  if (byId("joins").childElementCount >= 12) return;
  const row = element("div", "", "join");
  const pair = element("div", "", "pair");
  const connector = element("span", "↔", "join-connector");
  connector.setAttribute("aria-hidden", "true");
  pair.append(
    columnSelect(join?.left_table, join?.left_column, "First join column"),
    connector,
    columnSelect(join?.right_table, join?.right_column, "Second join column"),
  );
  const approved = check("Allow this relationship", !join);
  const remove = button("Remove", () => row.remove());
  remove.className = "text-button";
  const actions = element("div", "", "review-actions");
  actions.append(approved.wrapper, remove);
  row.append(pair);
  if (join?.reason) row.append(element("p", join.reason, "meta"));
  row.append(actions);
  byId("joins").append(row);
}

byId("add-join").addEventListener("click", () => addJoin());

byId("edit-context").addEventListener("click", (event) => {
  run("Opening the glossary…", async () => {
    const result = await request("/api/workspace", { useKey: true });
    workspace = result.workspace;
    renderReview();
    show("review");
    status();
  }, event.currentTarget);
});

function returnToQuestions(message = "") {
  show("query");
  status(message);
  byId("edit-context").focus({ preventScroll: true });
}

byId("cancel-context-edit").addEventListener("click", () => {
  if (!busy) returnToQuestions();
});

byId("review-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy) return;
  const notes = [...byId("notes").children]
    .filter((note) => note.querySelector(".include").checked)
    .map((note) => ({
      id: note.dataset.id,
      text: note.querySelector("textarea").value,
      confirmed: note.querySelector(".confirm")?.checked || false,
    }));
  const glossary = { notes, new_notes: byId("new-notes").value };
  if (workspace.status === "ready") {
    const section = byId("glossary-section");
    const cancel = byId("cancel-context-edit");
    section.inert = true;
    cancel.disabled = true;
    await run("Saving workspace context…", async () => {
      const result = await request("/api/workspace/glossary", {
        method: "PATCH", useKey: true, data: { ...glossary, glossary_revision: workspace.glossary_revision },
      });
      workspace = result.workspace;
      returnToQuestions("Workspace context saved.");
    }, event.submitter);
    section.inert = false;
    cancel.disabled = false;
    if (currentScreen === "review") byId("status").scrollIntoView({ block: "nearest" });
    return;
  }
  run("Indexing the approved glossary…", async () => {
    const joins = [];
    for (const row of document.querySelectorAll(".join")) {
      if (!row.querySelector("input").checked) continue;
      const [left, right] = row.querySelectorAll("select");
      if (!left.value || !right.value) throw new Error("Choose both columns for every approved relationship.");
      const [left_table, left_column] = JSON.parse(left.value);
      const [right_table, right_column] = JSON.parse(right.value);
      joins.push({ left_table, left_column, right_table, right_column });
    }
    const result = await request("/api/workspace/approve", {
      method: "POST", useKey: true, data: { ...glossary, joins },
    });
    showWorkspace(result);
    byId("question").focus();
  }, event.submitter);
});

function renderSuggestions() {
  const matchingDemo = [...demoMap.values()].find((demo) => {
    if (!demo.suggestion_schema) return demo.name === workspace.name;
    return Object.entries(demo.suggestion_schema).every(([tableName, requiredColumns]) => {
      const table = workspace.tables.find((table) => table.name === tableName);
      return table && requiredColumns.every((columnName) => table.columns.some((column) => column.name === columnName));
    });
  });
  const questions = matchingDemo?.questions || [];
  byId("suggestion-panel").hidden = questions.length === 0;
  byId("suggestions").replaceChildren(...questions.map((question) => button(question, () => {
    byId("question").value = question;
    byId("question").focus();
  })));
}

function evidencePanel(label, content) {
  const details = element("details");
  details.append(element("summary", label), content);
  return details;
}

function renderResult(result) {
  const wrapper = element("div", "", "table-scroll");
  wrapper.tabIndex = 0;
  wrapper.setAttribute("role", "region");
  wrapper.setAttribute("aria-label", "Query results");
  const table = element("table");
  const header = element("tr");
  for (const column of result.columns) {
    const cell = element("th", column);
    cell.scope = "col";
    header.append(cell);
  }
  const head = element("thead");
  head.append(header);
  const body = element("tbody");
  for (const row of result.rows) {
    const line = element("tr");
    for (const cell of row) line.append(element("td", cell == null ? "—" : String(cell)));
    body.append(line);
  }
  table.append(head, body);
  wrapper.append(table);
  return wrapper;
}

function renderTurn(turn, open) {
  const card = element("details", "", "turn");
  card.open = open;
  const body = element("div", "", "turn-body");
  card.append(element("summary", turn.question), body);
  body.append(element("p", turn.answer));
  if (turn.result) {
    body.append(renderResult(turn.result));
    if (turn.result.truncated) body.append(element("p", "Result preview is limited.", "meta"));
  }
  if (turn.sql) body.append(evidencePanel("SQL", element("pre", turn.sql)));
  if (turn.evidence.length) {
    const list = element("ul");
    for (const note of turn.evidence) list.append(element("li", note.source + " · " + note.text));
    body.append(evidencePanel("Retrieved glossary entries", list));
  }
  if (turn.steps.length) {
    const list = element("ol");
    for (const step of turn.steps) list.append(element("li", step.name + " · " + step.detail));
    if (turn.input_tokens || turn.output_tokens) {
      list.append(element("li", "Model tokens · " + turn.input_tokens + " input, " + turn.output_tokens + " output"));
    }
    body.append(evidencePanel("Run steps", list));
  }
  return card;
}

byId("query-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = byId("question").value.trim();
  if (busy || !question) return;
  const history = byId("history");
  for (const previous of history.children) previous.open = false;
  byId("query-pending").hidden = false;
  await run("", async () => {
    const turn = await request("/api/workspace/question", {
      method: "POST", data: { question }, useKey: true,
    });
    const card = renderTurn(turn, true);
    history.prepend(card);
    byId("query-empty").hidden = true;
    byId("question").value = "";
    card.scrollIntoView({ block: "nearest" });
    status();
  }, event.submitter);
  byId("query-pending").hidden = true;
});

show(key ? "resume" : "upload");
loadDemos();
