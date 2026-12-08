/**
 * /btw – ask a quick side question while the main agent keeps working.
 *
 *   /btw why did you pick approach X?   ask (works while pi is busy, e.g. during subagents)
 *   /btw                                 reopen the side conversation
 *   /btw clear                           forget the side conversation
 *
 * The question is answered by a separate, tool-less model call that sees a text snapshot of the
 * current conversation. Nothing is written to the main session unless you press `s` in the
 * overlay, which adds the Q&A as context for the main agent's next turn (no interruption).
 */

import type { AgentMessage } from "@earendil-works/pi-agent-core";
import { type Message, uuidv7 } from "@earendil-works/pi-ai";
import type { ExtensionAPI, SessionEntry, Theme } from "@earendil-works/pi-coding-agent";
import { convertToLlm, getMarkdownTheme, serializeConversation } from "@earendil-works/pi-coding-agent";
import type { Component, TUI } from "@earendil-works/pi-tui";
import { Input, Key, Markdown, Text, matchesKey, truncateToWidth, visibleWidth } from "@earendil-works/pi-tui";

const MAX_TRANSCRIPT_CHARS = 300_000;

const SYSTEM_PROMPT = `You answer a quick side question ("by the way") from the user of a coding-agent session.
The transcript of the ongoing session is given below; the main agent may still be working on it right now.
You cannot run tools or change anything - answer only from the transcript and general knowledge.
Be concise, use Markdown. If the transcript does not contain the answer, say so plainly.`;

interface Exchange {
	question: string;
	answer: string;
	error?: string;
	done: boolean;
}

// Side conversation per main session file (survives runtime reloads)
const btwState: { bySession: Map<string, Exchange[]> } = ((globalThis as any).__piBtw ??= {
	bySession: new Map(),
});

function entryToMessage(entry: SessionEntry): AgentMessage | undefined {
	if (entry.type === "message") return entry.message;
	if (entry.type === "compaction") {
		return {
			role: "compactionSummary",
			summary: entry.summary,
			tokensBefore: entry.tokensBefore,
			timestamp: new Date(entry.timestamp).getTime(),
		} as AgentMessage;
	}
	return undefined;
}

/** Branch messages, honouring the latest compaction (summary + kept entries). */
function branchMessages(branch: SessionEntry[]): AgentMessage[] {
	let ci = -1;
	for (let i = branch.length - 1; i >= 0; i--) {
		if (branch[i].type === "compaction") {
			ci = i;
			break;
		}
	}
	let entries = branch;
	if (ci >= 0) {
		const c = branch[ci] as any;
		const firstKept = branch.findIndex((e) => e.id === c.firstKeptEntryId);
		entries = [branch[ci], ...(firstKept >= 0 ? branch.slice(firstKept, ci) : []), ...branch.slice(ci + 1)];
	}
	return entries.map(entryToMessage).filter((m): m is AgentMessage => m !== undefined);
}

function transcriptOf(ctx: any): string {
	let text = "";
	try {
		text = serializeConversation(convertToLlm(branchMessages(ctx.sessionManager.getBranch())));
	} catch (err) {
		text = `(could not serialize the conversation: ${String(err)})`;
	}
	if (text.length > MAX_TRANSCRIPT_CHARS) text = `[... earlier part truncated ...]\n${text.slice(-MAX_TRANSCRIPT_CHARS)}`;
	return text;
}

class BtwView implements Component {
	focused = false;
	private typing = false;
	private flash?: string;
	private scroll = 0;
	private follow = true;
	private viewH = 10;
	private bodyLen = 0;
	private readonly input: Input;
	private abort?: AbortController;
	private timer?: ReturnType<typeof setInterval>;
	private frame = 0;

	constructor(
		private tui: TUI,
		private theme: Theme,
		private history: Exchange[],
		private ask: (q: string, signal: AbortSignal, onDelta: () => void) => Promise<void>,
		private shareToMain: (ex: Exchange) => void,
		private close: () => void,
	) {
		this.input = new Input({ prompt: theme.fg("accent", "\u203a ") });
		const last = history[history.length - 1];
		if (last && !last.done) this.start(last);
		else if (!last) this.typing = true;
	}

	private get busy(): boolean {
		return Boolean(this.abort);
	}

	private start(ex: Exchange) {
		this.abort = new AbortController();
		this.follow = true;
		this.timer = setInterval(() => {
			this.frame++;
			this.tui.requestRender();
		}, 120);
		this.ask(ex.question, this.abort.signal, () => this.tui.requestRender())
			.catch((err) => {
				ex.error = this.abort?.signal.aborted ? "cancelled" : String(err?.message ?? err);
			})
			.finally(() => {
				ex.done = true;
				this.abort = undefined;
				if (this.timer) clearInterval(this.timer);
				this.timer = undefined;
				this.tui.requestRender();
			});
	}

	private submit() {
		const q = this.input.getValue().trim();
		if (!q || this.busy) return;
		this.input.setValue("");
		this.typing = false;
		const ex: Exchange = { question: q, answer: "", done: false };
		this.history.push(ex);
		this.start(ex);
	}

	private body(width: number): string[] {
		const th = this.theme;
		const out: string[] = [];
		const spinner = ["\u280b", "\u2819", "\u2839", "\u2838", "\u283c", "\u2834", "\u2826", "\u2827", "\u2807", "\u280f"];
		for (const ex of this.history) {
			out.push(...new Text(th.fg("accent", "\u203a btw: ") + ex.question, 0, 0).render(width), "");
			if (ex.answer.trim()) out.push(...new Markdown(ex.answer.trim(), 0, 0, getMarkdownTheme()).render(width));
			if (ex.error) out.push(th.fg(ex.error === "cancelled" ? "muted" : "error", `(${ex.error})`));
			else if (!ex.done) out.push(th.fg("muted", `${spinner[this.frame % spinner.length]} thinking\u2026`));
			out.push("");
		}
		if (this.history.length === 0) out.push(th.fg("muted", "Ask a side question about this session."));
		return out;
	}

	render(width: number): string[] {
		const th = this.theme;
		const innerW = Math.max(10, width - 2);
		const height = Math.max(10, Math.floor(this.tui.terminal.rows * 0.8) - 1);

		const footer: string[] = [th.fg("border", "\u2500".repeat(innerW))];
		if (this.flash) footer.push(th.fg("warning", ` ${this.flash}`));
		if (this.typing) {
			this.input.focused = this.focused;
			footer.push(this.input.render(innerW)[0] ?? "");
			footer.push(th.fg("muted", " Enter ask \u00b7 Esc stop typing"));
		} else {
			const parts = [this.busy ? "x cancel" : "i ask more", "s share with main agent", "\u2191\u2193/jk scroll", "c clear", "Esc/q close"];
			footer.push(th.fg("muted", ` ${parts.join(" \u00b7 ")}`));
		}

		const body = this.body(innerW);
		this.bodyLen = body.length;
		this.viewH = Math.max(3, height - 2 - footer.length);
		const maxScroll = Math.max(0, body.length - this.viewH);
		if (this.follow) this.scroll = maxScroll;
		this.scroll = Math.min(Math.max(0, this.scroll), maxScroll);
		const visible = body.slice(this.scroll, this.scroll + this.viewH);
		while (visible.length < this.viewH) visible.push("");

		const title = truncateToWidth(" btw \u00b7 side question (main session keeps running) ", innerW);
		const fill = Math.max(0, innerW - visibleWidth(title) - 1);
		const out = [th.fg("border", "\u256d\u2500") + th.fg("accent", title) + th.fg("border", `${"\u2500".repeat(fill)}\u256e`)];
		for (const line of [...visible, ...footer])
			out.push(th.fg("border", "\u2502") + truncateToWidth(line, innerW, "\u2026", true) + th.fg("border", "\u2502"));
		out.push(th.fg("border", `\u2570${"\u2500".repeat(innerW)}\u256f`));
		return out;
	}

	handleInput(data: string): void {
		this.flash = undefined;
		const maxScroll = Math.max(0, this.bodyLen - this.viewH);
		const move = (d: number) => {
			this.scroll = Math.min(Math.max(0, this.scroll + d), maxScroll);
			this.follow = this.scroll >= maxScroll;
		};

		if (this.typing) {
			if (matchesKey(data, "escape")) {
				this.typing = false;
				if (this.history.length === 0) return this.finish();
			} else if (matchesKey(data, "enter")) this.submit();
			else if (matchesKey(data, "ctrl+c")) {
				if (this.input.getValue()) this.input.setValue("");
				else this.typing = false;
			} else this.input.handleInput(data);
			this.tui.requestRender();
			return;
		}

		if (matchesKey(data, Key.escape) || data === "q" || matchesKey(data, "ctrl+c")) return this.finish();
		if (data === "i" || data === "a" || matchesKey(data, "enter")) {
			if (this.busy) this.flash = "Still answering \u2014 x to cancel";
			else this.typing = true;
		} else if (data === "x") {
			if (this.abort) this.abort.abort();
		} else if (data === "s") {
			const last = [...this.history].reverse().find((e) => e.done && !e.error && e.answer.trim());
			if (last) {
				this.shareToMain(last);
				this.flash = "Shared: the main agent sees this Q&A at its next turn";
			} else this.flash = "No finished answer to share yet";
		} else if (data === "c") {
			if (this.busy) this.abort?.abort();
			this.history.length = 0;
			this.typing = true;
		} else if (matchesKey(data, Key.up) || data === "k") move(-1);
		else if (matchesKey(data, Key.down) || data === "j") move(1);
		else if (matchesKey(data, Key.pageUp) || matchesKey(data, "ctrl+u")) move(-(this.viewH - 1));
		else if (matchesKey(data, Key.pageDown) || matchesKey(data, "ctrl+d") || data === " ") move(this.viewH - 1);
		else if (data === "g") {
			this.scroll = 0;
			this.follow = maxScroll === 0;
		} else if (data === "G") this.follow = true;
		else return;
		this.tui.requestRender();
	}

	private finish() {
		this.abort?.abort();
		if (this.timer) clearInterval(this.timer);
		this.timer = undefined;
		this.close();
	}

	invalidate(): void {}
}

export default function (pi: ExtensionAPI) {
	pi.registerCommand("btw", {
		description: "Ask a side question while the agent keeps working (/btw <question>, /btw clear)",
		handler: async (args, ctx) => {
			if (!ctx.hasUI || ctx.mode !== "tui") {
				ctx.ui?.notify?.("/btw needs the interactive TUI", "warning");
				return;
			}
			if (!ctx.model) {
				ctx.ui.notify("No model selected", "error");
				return;
			}
			const key = ctx.sessionManager.getSessionFile() ?? "(ephemeral)";
			let history = btwState.bySession.get(key);
			if (!history) btwState.bySession.set(key, (history = []));

			const q = (args ?? "").trim();
			if (q === "clear") {
				history.length = 0;
				ctx.ui.notify("btw conversation cleared", "info");
				return;
			}
			if (q) history.push({ question: q, answer: "", done: false });

			const model = ctx.model;
			const hist = history;
			const ask = async (question: string, signal: AbortSignal, onDelta: () => void) => {
				const ex = hist[hist.length - 1];
				// Snapshot of the main conversation (taken now, so it includes progress made meanwhile)
				const transcript = transcriptOf(ctx);
				const messages: Message[] = [
					{
						role: "user",
						content: [{ type: "text", text: `## Session transcript\n\n${transcript}` }],
						timestamp: Date.now(),
					} as Message,
				];
				// Earlier side Q&A, so follow-ups work
				for (const prev of hist.slice(0, -1)) {
					if (!prev.done || prev.error || !prev.answer.trim()) continue;
					messages.push({ role: "user", content: [{ type: "text", text: prev.question }], timestamp: Date.now() } as Message);
					messages.push({
						role: "assistant",
						content: [{ type: "text", text: prev.answer }],
						api: model.api,
						provider: model.provider,
						model: model.id,
						usage: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } },
						stopReason: "stop",
						timestamp: Date.now(),
					} as Message);
				}
				messages.push({ role: "user", content: [{ type: "text", text: question }], timestamp: Date.now() } as Message);

				const stream = ctx.modelRegistry.streamSimple(
					model,
					{ systemPrompt: SYSTEM_PROMPT, messages },
					{ signal, sessionId: uuidv7() } as any,
				);
				let streamed = "";
				for await (const ev of stream as any) {
					if (ev?.type === "text_delta" && typeof ev.delta === "string") {
						streamed += ev.delta;
						ex.answer = streamed;
						onDelta();
					}
				}
				const final: any = await (stream as any).result();
				if (final?.stopReason === "aborted") throw new Error("cancelled");
				if (final?.stopReason === "error") throw new Error(final.errorMessage ?? "model error");
				const text = (final?.content ?? [])
					.filter((c: any) => c.type === "text")
					.map((c: any) => c.text)
					.join("\n");
				if (text.trim()) ex.answer = text;
			};

			const share = (ex: Exchange) => {
				pi.sendMessage(
					{
						customType: "btw",
						content: `[Side question the user asked (answered separately, for your context)]\nQ: ${ex.question}\nA: ${ex.answer}`,
						display: true,
					},
					{ deliverAs: "nextTurn" },
				);
			};

			await ctx.ui.custom(
				(tui: TUI, theme: Theme, _kb: unknown, done: (v: undefined) => void) =>
					new BtwView(tui, theme, hist, ask, share, () => done(undefined)),
				{ overlay: true, overlayOptions: { anchor: "center", width: "85%", maxHeight: "80%" } },
			);
		},
	});
}
