      case "faceless-tab": {
        const st = facelessState();
        st.tab = target.dataset.tab === "image" ? "image" : "wizard";
        facelessPaintPage();
        return;
      }
      case "faceless-step": {
        const st = facelessState();
        const step = Number(target.dataset.step);
        if (!Number.isInteger(step) || step < 0 || step > 6) return;
        if (step > 0 && !(st.spec.topic || "").trim()) {
          toast("Pick a topic first.", true);
          st.step = 0;
          facelessPaintPage({ scroll: "flow" });
          return;
        }
        st.tab = "wizard";
        st.step = step;
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-prev": {
        const st = facelessState();
        st.step = Math.max(0, (Number(st.step) || 0) - 1);
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-next": {
        const st = facelessState();
        if ((Number(st.step) || 0) === 0 && !(st.spec.topic || "").trim()) {
          toast("Pick a topic first.", true);
          document.getElementById("fl-topic")?.focus();
          return;
        }
        st.step = Math.min(6, (Number(st.step) || 0) + 1);
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-idea-pick": {
        const st = facelessState();
        const idea = (st.catalog?.topic_ideas || [])[Number(target.dataset.index)];
        if (!idea) return;
        st.spec.topic = idea;
        facelessSaveDraft(st);
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-set": {
        const st = facelessState();
        const field = target.dataset.field || "";
        const value = target.dataset.value || "";
        if (field === "scenes") st.spec.scenes = Math.max(3, Math.min(6, Number(value) || 4));
        else if (["voice", "language", "soundtrack", "look", "caption_style", "ratio", "schedule_mode"].includes(field)) st.spec[field] = value;
        else return;
        if (field === "schedule_mode" && value === "draft") st.spec.integration_ids = [];
        facelessSaveDraft(st);
        facelessPaintPage();
        return;
      }
      case "faceless-music-pick": {
        document.getElementById("fl-music-file")?.click();
        return;
      }
      case "faceless-sound-preview": {
        const st = facelessState();
        const mood = target.dataset.value || "";
        if (!mood || mood === "none") return;
        const file = mood === "custom" ? (st.spec.soundtrack_file || "") : "";
        if (mood === "custom" && !file) { toast("Upload a music file first.", true); return; }
        const key = mood === "custom" ? `custom:${file}` : mood;
        const wasPlaying = st.soundPreview?.audio && !st.soundPreview.audio.paused;
        const same = st.soundPreview?.mood === key;
        if (st.soundPreview?.audio) { try { st.soundPreview.audio.pause(); } catch {} }
        if (wasPlaying && same) {
          st.soundPreview = null;
          facelessPaintPage();
          return;
        }
        const src = mood === "custom"
          ? `/api/v1/faceless/music/${encodeURIComponent(file)}`
          : `/api/v1/faceless/soundtrack/${encodeURIComponent(mood)}`;
        const audio = new Audio(src);
        st.soundPreview = { mood: key, audio };
        audio.addEventListener("ended", () => {
          if (state.faceless?.soundPreview?.audio === audio) {
            state.faceless.soundPreview = null;
            if (state.faceless.tab === "wizard") facelessPaintPage();
          }
        });
        audio.play().catch(() => {
          st.soundPreview = null;
          toast("Could not play the soundtrack preview.", true);
          facelessPaintPage();
        });
        facelessPaintPage();
        return;
      }
      case "faceless-toggle-extra": {
        const st = facelessState();
        const id = target.dataset.value || "";
        const set = new Set(Array.isArray(st.spec.extras) ? st.spec.extras : []);
        if (set.has(id)) set.delete(id); else set.add(id);
        const order = (st.catalog?.extras || []).map((x) => x.id);
        st.spec.extras = [...set].sort((a, b) => order.indexOf(a) - order.indexOf(b));
        facelessSaveDraft(st);
        facelessPaintPage();
        return;
      }
      case "faceless-toggle-integration": {
        const st = facelessState();
        const id = target.dataset.value || "";
        const list = Array.isArray(st.spec.integration_ids) ? [...st.spec.integration_ids] : [];
        const at = list.indexOf(id);
        if (at >= 0) list.splice(at, 1); else list.push(id);
        st.spec.integration_ids = list;
        facelessSaveDraft(st);
        facelessPaintPage();
        return;
      }
      case "faceless-create": {
        const st = facelessState();
        if (st.busy) return;
        if (facelessJobActive(st.activeJob)) { toast("A video is already rendering — wait for it to finish.", true); return; }
        const topic = (st.spec.topic || "").trim();
        if (!topic) {
          st.step = 0;
          st.tab = "wizard";
          facelessPaintPage({ scroll: "flow" });
          toast("Pick a topic first.", true);
          return;
        }
        if (!st.ready?.pollinations_key) { toast("Add a Pollinations key in AI setup first.", true); return; }
        if (st.ready?.ffmpeg === false) { toast("ffmpeg is not configured on this computer.", true); return; }
        const mode = st.spec.schedule_mode || "draft";
        let scheduleMs = null;
        if (mode === "schedule") {
          const raw = st.spec.schedule_at || "";
          const ms = raw ? new Date(raw).getTime() : NaN;
          if (!raw || !Number.isFinite(ms)) { toast("Pick a date and time for the schedule.", true); return; }
          if (ms <= Date.now() - 60000) { toast("Pick a future date and time for the schedule.", true); return; }
          scheduleMs = ms;
        }
        const payload = {
          topic,
          scenes: Number(st.spec.scenes) || 4,
          voice: st.spec.voice,
          language: st.spec.language,
          soundtrack: st.spec.soundtrack,
          look: st.spec.look,
          caption_style: st.spec.caption_style,
          extras: Array.isArray(st.spec.extras) ? st.spec.extras : [],
          ratio: st.spec.ratio,
          name: (st.spec.name || "").trim(),
          schedule_mode: mode,
          integration_ids: mode === "draft" ? [] : (Array.isArray(st.spec.integration_ids) ? st.spec.integration_ids : []),
        };
        if (st.spec.soundtrack === "custom") {
          if (!st.spec.soundtrack_file) {
            st.step = 2;
            facelessPaintPage({ scroll: "flow" });
            toast("Upload a music file first.", true);
            return;
          }
          payload.soundtrack_file = st.spec.soundtrack_file;
          payload.soundtrack_name = st.spec.soundtrack_name || "";
        }
        if (scheduleMs != null) payload.schedule_at = scheduleMs;
        st.busy = true;
        st.error = "";
        facelessPaintPage();
        try {
          const res = await api("/faceless/videos", { method: "POST", body: payload });
          st.busy = false;
          const video = res.video;
          st.videos = [video, ...(st.videos || []).filter((v) => v.id !== video.id)].slice(0, 12);
          facelessWatch(res.job, video.id);
          if (facelessPageActive()) {
            facelessPaintPage();
            document.getElementById("faceless-progress")?.scrollIntoView({ behavior: "smooth", block: "center" });
          }
          toast("Rendering your faceless video…");
        } catch (err) {
          st.busy = false;
          st.error = err.message;
          if (facelessPageActive()) facelessPaintPage();
          toast(err.message, true);
        }
        return;
      }
      case "faceless-open": {
        const st = facelessState();
        const id = target.dataset.id || "";
        if (!(st.videos || []).some((v) => v.id === id)) return;
        st.activeVideoId = id;
        st.tab = "wizard";
        facelessPaintPage({ scroll: "result" });
        return;
      }
      case "faceless-new": {
        const st = facelessState();
        const defaults = facelessDefaultSpec();
        const keep = {
          voice: st.spec.voice,
          language: st.spec.language,
          soundtrack: st.spec.soundtrack,
          soundtrack_file: st.spec.soundtrack_file || "",
          soundtrack_name: st.spec.soundtrack_name || "",
          look: st.spec.look,
          caption_style: st.spec.caption_style,
          extras: [...(st.spec.extras || [])],
          ratio: st.spec.ratio,
        };
        st.spec = { ...defaults, ...keep, topic: "", name: "", schedule_mode: "draft", schedule_at: "", integration_ids: [] };
        st.step = 0;
        st.tab = "wizard";
        st.activeVideoId = null;
        st.activeJob = null;
        st.error = "";
        facelessSaveDraft(st);
        facelessPaintPage({ scroll: "flow" });
        return;
      }
      case "faceless-delete": {
        const st = facelessState();
        const id = target.dataset.id || "";
        const row = (st.videos || []).find((v) => v.id === id);
        if (!row) return;
        try {
          await api(`/faceless/videos/${encodeURIComponent(id)}`, { method: "DELETE" });
          st.videos = (st.videos || []).filter((v) => v.id !== id);
          if (st.activeVideoId === id) st.activeVideoId = null;
          if (row.job && st.activeJob && st.activeJob.id === row.job.id) st.activeJob = null;
          toast("Video deleted.");
        } catch (err) {
          toast(err.message, true);
        }
        if (facelessPageActive()) facelessPaintPage();
        return;
      }
      case "faceless-studio-generate": {
        const st = facelessState();
        const img = st.image;
        const promptEl = document.getElementById("faceless-studio-prompt");
        const modelEl = document.getElementById("faceless-studio-model");
        const msg = document.getElementById("faceless-studio-msg");
        const previewBox = document.getElementById("faceless-studio-preview");
        const btn = target;
        if (img.busy) return;
        const prompt = (promptEl?.value || "").trim();
        if (!prompt) {
          if (msg) msg.textContent = "Type a prompt first.";
          return;
        }
        img.prompt = prompt;
        img.model = (modelEl?.value || "").trim();
        const ratio = facelessRatio(img.ratio);
        img.busy = true;
        img.error = "";
        btn.disabled = true;
        const oldLabel = btn.innerHTML;
        btn.innerHTML = `<span class="spinner"></span> Generating…`;
        if (msg) msg.textContent = "Creating image with Pollinations… this can take up to a minute.";
        if (previewBox) previewBox.innerHTML = `<div class="faceless-loading"><span class="spinner"></span><span>Generating image…</span></div>`;
        try {
          const res = await api("/faceless/image", { method: "POST", body: { prompt, model: img.model || undefined, width: ratio.w, height: ratio.h } });
          img.current = res;
          img.images = [res, ...(img.images || []).filter((it) => it.filename !== res.filename)];
          if (previewBox) previewBox.innerHTML = facelessImagePreviewHtml(img.current);
          const gallery = document.getElementById("faceless-studio-gallery");
          if (gallery) gallery.innerHTML = facelessGalleryHtml(img.images, img.current);
          const count = document.getElementById("faceless-studio-count");
          if (count) count.textContent = `${img.images.length} generated`;
          if (msg) msg.textContent = `Done · ${res.width}×${res.height} · ${Math.max(1, Math.round((res.bytes || 0) / 1024))} KB`;
          toast("Image generated.");
        } catch (err) {
          img.error = err.message;
          if (previewBox) previewBox.innerHTML = facelessImagePreviewHtml(img.current);
          if (msg) msg.innerHTML = `<span style="color:var(--danger)">${esc(err.message)}</span>`;
          toast(err.message, true);
        } finally {
          img.busy = false;
          btn.disabled = false;
          btn.innerHTML = oldLabel;
        }
        return;
      }
      case "faceless-idea": {
        const idea = FACELESS_IDEAS[Number(target.dataset.idea)];
        const textarea = document.getElementById("faceless-studio-prompt");
        if (idea && textarea) {
          textarea.value = idea.prompt;
          facelessState().image.prompt = idea.prompt;
          textarea.focus();
        }
        return;
      }
      case "faceless-ratio": {
        const id = target.dataset.ratio;
        if (!FACELESS_RATIOS.some((r) => r.id === id)) return;
        const img = facelessState().image;
        img.ratio = id;
        document.querySelectorAll('[data-action="faceless-ratio"]').forEach((b) => b.classList.toggle("on", b.dataset.ratio === id));
        const dim = facelessRatio(id);
        const size = document.getElementById("faceless-studio-size");
        if (size) size.value = `${dim.w} × ${dim.h}`;
        return;
      }
      case "faceless-pick": {
        const img = facelessState().image;
        const item = (img.images || []).find((it) => it.filename === target.dataset.filename);
        if (!item) return;
        img.current = item;
        const previewBox = document.getElementById("faceless-studio-preview");
        if (previewBox) previewBox.innerHTML = facelessImagePreviewHtml(item);
        document.querySelectorAll(".faceless-thumb").forEach((b) => b.classList.toggle("on", b.dataset.filename === item.filename));
        return;
      }
      case "faceless-reload": {
        const st = facelessState();
        st.integrationsLoaded = false;
        st.integrationsError = "";
        renderFaceless();
        return;
      }
