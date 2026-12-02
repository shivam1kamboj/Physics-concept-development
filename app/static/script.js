window.onload = function () {
    const button = document.getElementById("analyze-btn");
    const resultsDiv = document.getElementById("results");
    const loading = document.getElementById("loading");
    const problemInput = document.getElementById("problem_input");

    // ---- New: Upload elements ----
    const fileInput = document.getElementById("problem_file");
    const dropzone = document.getElementById("dropzone");
    const preview = document.getElementById("preview");
    const previewContent = document.getElementById("preview-content");

    // ---------- Helpers ----------
    function clearNode(node) {
        while (node.firstChild) node.removeChild(node.firstChild);
    }

    function showPreview(file) {
        if (!file) { preview.style.display = "none"; clearNode(previewContent); return; }

        preview.style.display = "block";
        clearNode(previewContent);

        const ext = (file.name.split(".").pop() || "").toLowerCase();
        if (["png", "jpg", "jpeg", "gif"].includes(ext)) {
            const url = URL.createObjectURL(file);
            const img = document.createElement("img");
            img.src = url;
            img.alt = "Uploaded figure";
            img.style.maxWidth = "100%";
            img.onload = () => URL.revokeObjectURL(url);
            previewContent.appendChild(img);
        } else if (ext === "pdf") {
            const p = document.createElement("p");
            p.textContent = `Selected PDF: ${file.name}`;
            previewContent.appendChild(p);
        } else {
            const p = document.createElement("p");
            p.textContent = `Selected: ${file.name}`;
            previewContent.appendChild(p);
        }
    }

    function setLoading(isLoading) {
        loading.style.display = isLoading ? "block" : "none";
    }

    // ---------- Analyze button ----------
    if (button) {
        button.onclick = async function () {
            const input = problemInput.value || "";
            const subject = document.getElementById("subject_select").value; // Grab the subject
            clearNode(resultsDiv);
            setLoading(true);
          
            const hasFile = fileInput && fileInput.files && fileInput.files.length > 0;
          
            // Optional: 25s timeout to avoid hanging requests
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), 150000);
          
            try {
              let data, response;
          
              if (hasFile) {
                // multipart/form-data → /analyze
                const fd = new FormData();
                fd.append("problem_text", input);
                fd.append("problem_file", fileInput.files[0]); // matches Flask key
                fd.append("subject", subject);
          
                response = await fetch("/analyze", {
                  method: "POST",
                  body: fd,
                  signal: controller.signal
                });
              } else {
                // JSON → /extract_ai
                response = await fetch("/extract_ai", {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ problem_text: input, subject: subject }),
                  signal: controller.signal
                });
              }
          
              // Try to parse JSON regardless of ok/not-ok so we can read {error: "..."}
              let payload;
              try {
                payload = await response.json();
              } catch {
                payload = {};
              }
          
              clearTimeout(timeoutId);
              setLoading(false);
          
              if (!response.ok) {
                const msg =
                  payload.error ||
                  (response.status === 400
                    ? "No input provided. Please type a problem or attach a file."
                    : response.status === 402
                    ? "AI service credits exhausted. Please verify prepay balance in Google AI Studio."
                    : response.status === 429
                    ? "AI rate limit reached. Please wait a few moments before submitting again."
                    : response.status === 413
                    ? "Upload too large (over 10 MB). Please compress the PDF or paste the text."
                    : response.status === 415
                    ? "Unsupported file type or file signature mismatch."
                    : response.status === 422
                    ? "Couldn’t process this upload. For PDFs, ensure it has selectable text. For images, please type the problem text instead."
                    : "Server error. Please try again.");
                const errorDiv = document.createElement("div");
                errorDiv.style.color = "red";
                errorDiv.textContent = msg;
                resultsDiv.appendChild(errorDiv);
                return;
              }
          
              if (payload.error) {
                const errorDiv = document.createElement("div");
                errorDiv.style.color = "red";
                errorDiv.textContent = payload.error;
                resultsDiv.appendChild(errorDiv);
                return;
              }
          
              // Render concepts
              const concepts = Array.isArray(payload.concepts) ? payload.concepts : [];
              renderConcepts(concepts, resultsDiv, input);
          
              // Show saved file link/preview
              if (payload.file && payload.file.stored_name && payload.file.ext) {
                const fileBlock = document.createElement("div");
                fileBlock.style.marginTop = "14px";
          
                const label = document.createElement("div");
                label.style.fontWeight = "600";
                label.textContent = "Attached file:";
                fileBlock.appendChild(label);
          
                const link = document.createElement("a");
                link.href = `/uploads/${encodeURIComponent(payload.file.stored_name)}`;
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                link.textContent = `${payload.file.original_name || payload.file.stored_name}`;
                fileBlock.appendChild(link);
          
                if (["png", "jpg", "jpeg", "gif"].includes(payload.file.ext)) {
                  const img = document.createElement("img");
                  img.src = `/uploads/${encodeURIComponent(payload.file.stored_name)}`;
                  img.alt = "Uploaded figure";
                  img.style.maxWidth = "100%";
                  img.style.display = "block";
                  img.style.marginTop = "8px";
                  fileBlock.appendChild(img);
                }
          
                if (Array.isArray(payload.tags) && payload.tags.length) {
                  const tagsP = document.createElement("div");
                  tagsP.style.marginTop = "6px";
                  tagsP.style.fontSize = "12px";
                  tagsP.style.color = "#555";
                  tagsP.textContent = `Detected: ${payload.tags.join(", ")}`;
                  fileBlock.appendChild(tagsP);
                }
          
                resultsDiv.appendChild(fileBlock);
              }
            } catch (error) {
              clearTimeout(timeoutId);
              setLoading(false);
              const errorDiv = document.createElement("div");
              errorDiv.style.color = "red";
              errorDiv.textContent =
                error.name === "AbortError"
                  ? "Request timed out. Please check your connection and try again."
                  : "Failed to analyze. Please try again later.";
              resultsDiv.appendChild(errorDiv);
            }
          };          
    }

    // 🎙️ Voice-to-text (unchanged)
    const micBtn = document.getElementById("mic-btn");
    if (micBtn) {
        micBtn.onclick = function () {
            const recognition = new (window.SpeechRecognition || window.webkitSpeechRecognition)();
            recognition.lang = 'en-US';
            recognition.interimResults = false;
            recognition.maxAlternatives = 1;

            let hasResult = false;
            let endTimeout;

            micBtn.disabled = true;
            micBtn.textContent = "🎙️ Listening...";

            recognition.onresult = function (event) {
                hasResult = true;
                const transcript = event.results[0][0].transcript;
                problemInput.value = transcript;

                clearNode(resultsDiv);

                const confirmation = document.createElement("div");
                confirmation.style.marginTop = "15px";
                confirmation.style.color = "green";

                const message = document.createElement("strong");
                message.textContent = "✅ Problem transcribed.";
                confirmation.appendChild(message);

                confirmation.appendChild(document.createElement("br"));
                confirmation.appendChild(document.createElement("br"));

                const analyzeBtn = document.createElement("button");
                analyzeBtn.id = "analyze-spoken-btn";
                analyzeBtn.textContent = "Analyze Spoken Problem";
                analyzeBtn.onclick = () => {
                    document.getElementById("analyze-btn").click();
                };

                confirmation.appendChild(analyzeBtn);
                resultsDiv.appendChild(confirmation);
            };

            recognition.onerror = function (event) {
                alert("Voice recognition error: " + event.error);
                micBtn.textContent = "🎤 Speak your problem";
                micBtn.disabled = false;
                clearTimeout(endTimeout);
            };

            recognition.onend = function () {
                micBtn.textContent = "🎤 Speak your problem";
                micBtn.disabled = false;
                clearTimeout(endTimeout);

                if (!hasResult) {
                    const msg = document.createElement("div");
                    msg.style.color = "red";
                    msg.style.marginTop = "10px";
                    msg.textContent = "⚠️ No speech detected. Try again.";
                    resultsDiv.appendChild(msg);
                }
            };

            recognition.onspeechend = function () {
                // Stop listening 5 seconds after silence
                endTimeout = setTimeout(() => {
                    recognition.stop();
                }, 5000);
            };

            recognition.start();
        };
    }

    // ---------- Dropzone wiring (secure, no inline HTML) ----------
    if (dropzone && fileInput) {
        const activate = (e) => {
            e.preventDefault(); e.stopPropagation();
            dropzone.style.borderColor = "#2563eb";
        };
        const deactivate = (e) => {
            e.preventDefault(); e.stopPropagation();
            dropzone.style.borderColor = "#888";
        };

        dropzone.addEventListener("click", () => fileInput.click());
        dropzone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") fileInput.click(); });

        ["dragenter", "dragover"].forEach(evt => dropzone.addEventListener(evt, activate));
        ["dragleave", "drop"].forEach(evt => dropzone.addEventListener(evt, deactivate));

        dropzone.addEventListener("drop", (e) => {
            e.preventDefault(); e.stopPropagation();
            const dt = e.dataTransfer;
            if (dt && dt.files && dt.files[0]) {
              // Some browsers don’t allow direct assignment; use a DataTransfer shim
              try {
                fileInput.files = dt.files;
              } catch {
                const shim = new DataTransfer();
                for (let i = 0; i < dt.files.length; i++) shim.items.add(dt.files[i]);
                fileInput.files = shim.files;
              }
              showPreview(fileInput.files[0]);
            }
          });
          
        fileInput.addEventListener("change", (e) => {
            if (e.target.files && e.target.files[0]) showPreview(e.target.files[0]);
            else { preview.style.display = "none"; clearNode(previewContent); }
        });
    }

    // ---------- Existing rendering logic (safe) ----------
    function renderConcepts(conceptsArray, resultsDiv, originalInput) {
        conceptsArray.forEach(block => {
            const lines = String(block).split("\n").filter(line => line.trim());
            const concept = document.createElement("div");
            concept.className = "concept-card";

            lines.forEach(line => {
                const trimmed = line.trim();
            
                // Map exact headings to labels we show
                const mappings = [
                    { key: "Model:", label: "Model:" },
                    { key: "Visualize – Pictorial:", label: "Visualize – Pictorial:" },
                    { key: "Visualize – Graphical:", label: "Visualize – Graphical:" },
                    { key: "Why it applies:", label: "Why it applies:" },
                    { key: "Modeling Advice:", label: "Modeling Advice:" },
                    { key: "Assess:", label: "Assess:" },
                    { key: "Pitfalls:", label: "Pitfalls:" }
                ];
            
                // Title line
                if (trimmed.startsWith("Concept:")) {
                    const h3 = document.createElement("h3");
                    h3.textContent = trimmed.replace("Concept:", "").trim();
                    concept.appendChild(h3);
                    return;
                }
            
                // Section lines
                for (const m of mappings) {
                    if (trimmed.startsWith(m.key)) {
                        const p = document.createElement("p");
                        const strong = document.createElement("strong");
                        strong.textContent = m.label + " ";
                        p.appendChild(strong);
            
                        const span = document.createElement("span");
                        span.textContent = trimmed.replace(m.key, "").trim();
                        p.appendChild(span);
            
                        concept.appendChild(p);
                        return;
                    }
                }
            
                // Fallback: if a stray line appears, show as plain text
                const p = document.createElement("p");
                p.textContent = trimmed;
                concept.appendChild(p);
            });
            

            resultsDiv.appendChild(concept);
        });

        if (originalInput && originalInput.trim() !== "") {
            const followUpBtn = document.createElement("button");
            followUpBtn.textContent = "🔁 Give me a simple analogy";
            followUpBtn.onclick = async function () {
                followUpBtn.disabled = true;
                followUpBtn.textContent = "Loading analogy...";

                try {
                    const analogyResponse = await fetch("/get_analogy", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ problem_text: originalInput })
                    });

                    const analogyData = await analogyResponse.json();

                    const analogyDiv = document.createElement("div");
                    analogyDiv.className = "analogy";
                    analogyDiv.style.marginTop = "20px";
                    analogyDiv.style.fontStyle = "italic";

                    if (analogyData.analogy) {
                        analogyDiv.textContent = `Analogy: ${analogyData.analogy}`;
                        followUpBtn.remove();
                    } else {
                        analogyDiv.textContent = "Error: Could not fetch analogy.";
                        followUpBtn.textContent = "Try again";
                        followUpBtn.disabled = false;
                    }

                    resultsDiv.appendChild(analogyDiv);
                } catch (err) {
                    const errorDiv = document.createElement("div");
                    errorDiv.style.color = "red";
                    errorDiv.style.marginTop = "10px";
                    errorDiv.textContent = "⚠️ Failed to fetch analogy from server.";
                    resultsDiv.appendChild(errorDiv);
                }
            };

            resultsDiv.appendChild(followUpBtn);
        }
    }
};
