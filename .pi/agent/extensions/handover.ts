/**
 * Handover: continue the current work in a fresh session.
 *
 *   /handover [focus]   the agent writes a brief (skill "handover") and calls the `handover` tool;
 *                       once it has settled, this session is replaced by a new one in the same
 *                       pi process, which gets the brief as first message and carries on.
 *
 * Carried over besides the brief: model, thinking level, thread board (threads extension) and
 * running background subagent jobs (subagent extension). The old session stays in /resume.
 *
 * Tools cannot replace a session (only commands can), hence tool -> agent_settled -> command.
 */

import { appendFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

const TOOL = "handover";
const SWITCH_COMMAND = "handover-switch";
const THREADS_ENTRY = "threads-state";
const THREADS_TOOL = "thread";

interface Carry {
	/** New session file: only that session may pick this up. */
	file?: string;
	oldFile?: string;
	provider?: string;
	model?: string;
	thinking: ReturnType<ExtensionAPI["getThinkingLevel"]>;
}

// Extensions are re-instantiated for the new session; globalThis survives.
const shared: { carry?: Carry; disarm?: () => void; keepAlive?: ReturnType<typeof setInterval> } = ((
	globalThis as any
).__piHandover ??= {});

const LOG = join(homedir(), ".pi/agent/handover.log");

function log(line: string) {
	try {
		appendFileSync(LOG, `${new Date().toISOString()} [${process.pid}] ${line}\n`);
	} catch {
		/* diagnostics only */
	}
}

function stdinState(): string {
	const s = process.stdin;
	return `stdin: paused=${s.isPaused()} ended=${s.readableEnded} destroyed=${s.destroyed} raw=${s.isRaw} listeners=${s.listenerCount("data")}`;
}

/**
 * In long-running sessions pi sometimes quit in the middle of the switch with code 0 and nobody calling
 * process.exit(): the event loop had run empty (2026-12-23, -27, -30; what drops the last handle is unknown).
 * A referenced timer keeps the loop alive. It stays for the life of the process; pi quits via process.exit().
 */
function keepAlive() {
	shared.keepAlive ??= setInterval(() => {}, 60_000);
}

/**
 * Until the first run of the new session has settled, log how pi exits and print how to continue. A stack
 * without an "at exit" frame means the event loop ran empty. A "switch" line in the log with neither
 * "settled" nor "exit" after it means the process was killed hard.
 */
function armExitGuard(hint: string) {
	shared.disarm?.();
	const onExit = (code: number) => {
		log(`exit code=${code} before the first run settled; ${stdinState()}\n${new Error("exit called from").stack}`);
		process.stderr.write(`\nHandover interrupted. Continue with:\n  ${hint}\n`);
	};
	process.on("exit", onExit);
	shared.disarm = () => {
		process.off("exit", onExit);
		shared.disarm = undefined;
	};
}

/** Latest state of the threads extension on the active branch. */
function threadsState(ctx: ExtensionContext): any | undefined {
	for (const entry of [...(ctx.sessionManager.getBranch() as any[])].reverse()) {
		let state: any;
		if (entry.type === "custom" && entry.customType === THREADS_ENTRY) state = entry.data;
		else if (entry.type === "message" && entry.message?.role === "toolResult" && entry.message.toolName === THREADS_TOOL)
			state = entry.message.details?.state;
		if (Array.isArray(state?.threads)) return JSON.parse(JSON.stringify(state));
	}
	return undefined;
}

function kickoff(brief: string, oldFile?: string): string {
	return [
		"[handover] You are taking over a running piece of work from a previous session, which is now closed. " +
			"The brief below was written by the agent of that session. Continue seamlessly from its next step: " +
			"do not redo finished work or re-ask settled questions. Check the actual state (files, git, processes) before " +
			"relying on it. If the brief says the work is finished or waiting for the user, do not start anything: " +
			"say in a few lines where things stand and what you need.",
		oldFile ? `Full transcript of the old session, only if a detail is missing from the brief: ${oldFile}` : "",
		brief,
	]
		.filter(Boolean)
		.join("\n\n");
}

export default function (pi: ExtensionAPI) {
	let pending: string | undefined;
	/** Old session whose background subagent jobs now belong to this one. */
	let adoptJobsFrom: string | undefined;

	function registerTool() {
		pi.registerTool({
			name: TOOL,
			label: "Handover",
			description:
				"Replace this session with a fresh one (same model) that continues the work from `brief`. " +
				"Only when the user explicitly asks for a handover; read the `handover` skill first. " +
				"Call it alone and last: the switch happens right after it.",
			parameters: Type.Object({
				brief: Type.String({ description: "Self-contained handover brief in markdown, structured as described in the handover skill" }),
			}),
			async execute(_id, params, _signal, _onUpdate, ctx) {
				const brief = params.brief.trim();
				if (!brief) throw new Error("The brief is empty.");
				if (ctx.hasPendingMessages())
					throw new Error("The user has queued another message. Handle it first, then hand over with an updated brief.");
				pending = brief;
				return {
					content: [{ type: "text" as const, text: "Brief accepted. Switching to the new session." }],
					details: {},
					terminate: true,
				};
			},
		});
	}

	pi.on("session_start", async (_event, ctx) => {
		// not for subagents (rpc) or print mode
		if (ctx.mode === "tui") registerTool();

		const carry = shared.carry;
		if (!carry || carry.file !== ctx.sessionManager.getSessionFile()) return;
		shared.carry = undefined;
		adoptJobsFrom = carry.oldFile;
		if (carry.provider && carry.model && (ctx.model?.provider !== carry.provider || ctx.model?.id !== carry.model)) {
			const model = ctx.modelRegistry.find(carry.provider, carry.model);
			if (!model || !(await pi.setModel(model)))
				ctx.ui.notify(`Handover: could not restore model ${carry.provider}/${carry.model}`, "warning");
		}
		pi.setThinkingLevel(carry.thinking);
	});

	// Adopt background jobs only once the brief is running, so a result can never start a turn before it.
	pi.on("agent_start", (_event, ctx) => {
		if (!adoptJobsFrom) return;
		const from = adoptJobsFrom;
		adoptJobsFrom = undefined;
		const bg = (globalThis as any).__piSubagentBg;
		for (const job of bg?.jobs ?? []) {
			if (job.sessionFile !== from || job.delivered) continue;
			job.sessionFile = ctx.sessionManager.getSessionFile();
			if (job.status !== "running") bg.deliver?.(job);
		}
	});

	// A message typed after the brief was written would be lost in the switch: stay here instead.
	pi.on("input", (event, ctx) => {
		if (pending && event.source !== "extension") {
			pending = undefined;
			ctx.ui.notify("Handover cancelled because you sent a message. Run /handover again when ready.", "warning");
		}
		return { action: "continue" as const };
	});

	pi.on("agent_settled", () => {
		// Quitting aborts the run, which settles it just before the exit: wait a moment before trusting it.
		const disarm = shared.disarm;
		if (disarm)
			setTimeout(() => {
				if (shared.disarm !== disarm) return;
				disarm();
				log(`settled; ${stdinState()}`);
			}, 5000).unref();
		if (pending) pi.sendUserMessage(`/${SWITCH_COMMAND}`, { expandPromptTemplates: true });
	});

	pi.registerCommand("handover", {
		description: "Hand the work over to a fresh session (same model) and close this one: /handover [focus]",
		handler: async (args, ctx) => {
			if (ctx.mode !== "tui") return ctx.ui.notify("/handover needs the interactive mode", "error");
			await ctx.waitForIdle();
			pi.sendUserMessage(`/skill:handover ${args.trim()}`.trim(), { expandPromptTemplates: true });
		},
	});

	pi.registerCommand(SWITCH_COMMAND, {
		description: "(internal) switch to the new session after the handover tool",
		handler: async (_args, ctx) => {
			const brief = pending;
			pending = undefined;
			if (!brief) return ctx.ui.notify("No handover brief yet. Use /handover.", "info");

			// Plain data only: pi and ctx are stale once the session has been replaced.
			const oldFile = ctx.sessionManager.getSessionFile();
			const threads = threadsState(ctx);
			const carry: Carry = {
				oldFile,
				provider: ctx.model?.provider,
				model: ctx.model?.id,
				thinking: pi.getThinkingLevel(),
			};
			log(`switch from ${oldFile}; ${stdinState()}`);
			keepAlive();
			// Until the new session exists, the brief is only in the old one.
			armExitGuard(oldFile ? `pi --session '${oldFile}' /handover` : "pi --resume");
			const result = await ctx.newSession({
				parentSession: oldFile,
				setup: async (sm) => {
					// runs before session_start of the new session
					carry.file = sm.getSessionFile();
					shared.carry = carry;
					log(`new session ${carry.file}; ${stdinState()}`);
					if (carry.file) armExitGuard(`pi --session '${carry.file}' 'Continue with the handover brief'`);
					if (threads) sm.appendCustomEntry(THREADS_ENTRY, threads);
				},
				withSession: async (next) => {
					await next.sendUserMessage(kickoff(brief, oldFile));
				},
			});
			if (result.cancelled) shared.disarm?.();
			if (result.cancelled) ctx.ui.notify("Handover cancelled: still in the old session", "warning");
		},
	});
}
