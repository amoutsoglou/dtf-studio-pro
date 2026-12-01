"""ai_chat.py - Settings suggestions, chat assistant, AI connection settings."""
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from core.i18n import tr
from ui.threads import post
from ai.client import AIConfig, PROVIDERS, list_models, chat_stream, AIError
from ai.advisor import analyze_image, rule_suggest, ai_suggest, SYSTEM, settings_context


def suggest_flow(app, use_ai):
    s = app.s
    if not use_ai:
        ch, why = rule_suggest(analyze_image(app.src_rgba), s)
        _confirm(app, ch, "\n".join(why) or tr("The current settings look right for this image."))
        return
    cfg = AIConfig.load()
    app.status.config(text=tr("Asking the AI ({provider} · {model})…", provider=cfg.provider, model=cfg.model))

    def work():
        try:
            ch, reason = ai_suggest(cfg, app.src_rgba, s, use_image=False)
            post(lambda: _confirm(app, ch, reason))
        except Exception as ex:
            post(lambda ex=ex: messagebox.showerror("AI", tr("{ex}\n\nTry 'Automatic suggestions (no AI)'.", ex=ex)))
        post(lambda: app.status.config(text=""))
    threading.Thread(target=work, daemon=True).start()


def _confirm(app, changes, reason):
    if not changes:
        messagebox.showinfo(tr("Suggestions"), reason or tr("No changes."))
        return
    lines = [f"  {k}: {getattr(app.s, k, '?')} → {v}" for k, v in changes.items()]
    if messagebox.askyesno(tr("Suggestions"), tr("{reason}\n\nChanges:\n{lines}\n\nApply?",
                                                 reason=reason, lines="\n".join(lines))):
        app.apply_changes(changes)


class ChatWindow:
    def __init__(self, app):
        self.app = app
        self.cfg = AIConfig.load()
        self.top = tk.Toplevel(app.root)
        self.top.title(tr("Assistant – {provider} · {model}", provider=self.cfg.provider, model=self.cfg.model))
        self.top.geometry("620x640")
        self.txt = tk.Text(self.top, wrap="word", state="disabled", font=("Segoe UI", 10))
        self.txt.pack(fill="both", expand=True, padx=6, pady=6)
        self.txt.tag_config("me", foreground="#8fb8e8", font=("Segoe UI", 10, "bold"))
        self.txt.tag_config("err", foreground="#ff8080")
        b = ttk.Frame(self.top, padding=6)
        b.pack(fill="x")
        self.entry = tk.Text(b, height=3, wrap="word")
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", self._enter)
        ttk.Button(b, text=tr("Send"), command=self.send).pack(side="left", padx=4)
        ttk.Button(b, text=tr("Stop"), command=self.stop).pack(side="left")
        self.msgs = [{"role": "system", "content": SYSTEM}]
        self._stop = False
        self._write(tr("Ask anything about printing, Flexi settings, relief, etc. "
                       "The assistant sees the current settings.") + "\n\n")

    def _write(self, t, tag=None):
        self.txt.config(state="normal")
        self.txt.insert("end", t, tag)
        self.txt.see("end")
        self.txt.config(state="disabled")

    def _enter(self, e):
        if not (e.state & 0x1):  # Shift+Enter = new line
            self.send()
            return "break"

    def stop(self):
        self._stop = True

    def send(self):
        q = self.entry.get("1.0", "end").strip()
        if not q:
            return
        self.entry.delete("1.0", "end")
        self._write(tr("You: {q}", q=q) + "\n", "me")
        ctx = settings_context(self.app.s, self.app.result)
        self.msgs.append({"role": "user", "content": f"[{ctx}]\n{q}"})
        self._stop = False

        def work():
            buf = []
            try:
                for piece in chat_stream(self.cfg, self.msgs[-12:] if len(self.msgs) > 12 else self.msgs,
                                         stop=lambda: self._stop):
                    buf.append(piece)
                    post(lambda p=piece: self._write(p))
                self.msgs.append({"role": "assistant", "content": "".join(buf)})
                post(lambda: self._write("\n\n"))
            except Exception as ex:
                post(lambda ex=ex: self._write("\n[" + tr("Error: {ex}", ex=ex) + "]\n\n", "err"))
        self._write(tr("Assistant: "))
        threading.Thread(target=work, daemon=True).start()


class AISettingsDialog:
    def __init__(self, root):
        self.cfg = AIConfig.load()
        self.top = tk.Toplevel(root)
        self.top.title(tr("AI settings"))
        f = ttk.Frame(self.top, padding=10)
        f.pack(fill="both")
        self.provider = tk.StringVar(value=self.cfg.provider)
        self.url = tk.StringVar(value=self.cfg.base_url)
        self.model = tk.StringVar(value=self.cfg.model)
        self.key = tk.StringVar(value=self.cfg.api_key)
        ttk.Label(f, text=tr("Provider")).grid(row=0, column=0, sticky="w")
        cb = ttk.Combobox(f, values=list(PROVIDERS), textvariable=self.provider, state="readonly", width=12)
        cb.grid(row=0, column=1, sticky="w")
        cb.bind("<<ComboboxSelected>>", lambda e: self.url.set(PROVIDERS[self.provider.get()]))
        ttk.Label(f, text="URL").grid(row=1, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.url, width=44).grid(row=1, column=1, columnspan=2, sticky="w")
        ttk.Label(f, text=tr("Model")).grid(row=2, column=0, sticky="w")
        self.mcb = ttk.Combobox(f, textvariable=self.model, width=34)
        self.mcb.grid(row=2, column=1, sticky="w")
        ttk.Button(f, text=tr("List"), command=self.models).grid(row=2, column=2)
        ttk.Label(f, text=tr("API key")).grid(row=3, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.key, width=44, show="•").grid(row=3, column=1, columnspan=2, sticky="w")
        self.msg = ttk.Label(f, text="", wraplength=400)
        self.msg.grid(row=4, column=0, columnspan=3, sticky="w", pady=6)
        b = ttk.Frame(f)
        b.grid(row=5, column=0, columnspan=3, sticky="e")
        ttk.Button(b, text=tr("Test"), command=self.test).pack(side="left")
        ttk.Button(b, text=tr("Save"), command=self.save).pack(side="left", padx=4)

    def _cfg(self):
        c = AIConfig.load()
        c.provider, c.base_url, c.model, c.api_key = self.provider.get(), self.url.get(), self.model.get(), self.key.get()
        return c

    def models(self):
        try:
            m = list_models(self._cfg())
            self.mcb["values"] = m
            self.msg.config(text=tr("{n} models", n=len(m)))
        except Exception as ex:
            self.msg.config(text=str(ex))

    def test(self):
        c = self._cfg()
        c.timeout = 30
        self.msg.config(text=tr("Testing…"))

        def work():
            try:
                t = "".join(chat_stream(c, [{"role": "user", "content": "Reply only: OK"}]))
                post(lambda: self.msg.config(text=tr("Working: {reply}", reply=t[:80])))
            except Exception as ex:
                post(lambda ex=ex: self.msg.config(text=tr("Error: {ex}", ex=ex)))
        threading.Thread(target=work, daemon=True).start()

    def save(self):
        self._cfg().save()
        self.top.destroy()
