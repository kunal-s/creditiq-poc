import { ChevronLeft, Lock } from "lucide-react";
import { Chip } from "@/components/common/Panel";
import { LoadingBlock, QueryView } from "@/components/common/States";
import { t } from "@/config/terminology";
import { formatWhen } from "@/domain/admin";
import { pastReply, useCopilotChats, useCopilotPastChat } from "@/domain/copilot";
import { CopilotAnswer, Question } from "./CopilotAnswer";
import type { CopilotState } from "./copilotState";

// The Copilot's "Previous chats": the user's chats on this case, newest first, as the case assistant keeps them;
// one opened shows every question with its answer, to read only (a new question starts a new chat on "Ask").
// Test ids: copilot-previous, copilot-chat, copilot-past-chat, copilot-back, copilot-past-turn, copilot-past-failed.

export function CopilotHistory({ c }: { c: CopilotState }) {
  return c.pastChatId ? <PastChat c={c} chatId={c.pastChatId} /> : <ChatList c={c} />;
}

function ChatList({ c }: { c: CopilotState }) {
  const chats = useCopilotChats(c.caseId, true);
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4" data-testid="copilot-previous">
      <QueryView
        query={chats}
        compact
        loading={<LoadingBlock rows={3} />}
        isEmpty={(d) => d.chats.length === 0}
        empty={{ title: t("copilot.previous.empty"), description: t("copilot.previous.emptyBody") }}
      >
        {(d) => (
          <ul className="space-y-2">
            {d.chats.map((chat) => (
              <li key={chat.chat_id}>
                <button
                  type="button"
                  onClick={() => c.setPastChatId(chat.chat_id)}
                  className="w-full rounded border border-border bg-surface px-3 py-2.5 text-left hover:border-primary/40 hover:bg-accent/40 focus-visible:outline-2 focus-visible:outline-ring"
                  data-testid="copilot-chat"
                >
                  <span className="line-clamp-2 break-words text-[12.5px] font-medium text-foreground">
                    {chat.first_question ?? t("copilot.previous.untitled")}
                  </span>
                  <span className="tabular mt-1 block text-[11px] text-muted-foreground">
                    {formatWhen(chat.last_at)}
                    {" · "}
                    {t(
                      chat.turns === 1
                        ? "copilot.previous.questionsOne"
                        : "copilot.previous.questions",
                      {
                        n: chat.turns,
                      },
                    )}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </QueryView>
    </div>
  );
}

function PastChat({ c, chatId }: { c: CopilotState; chatId: string }) {
  const chat = useCopilotPastChat(c.caseId, chatId);
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3" data-testid="copilot-past-chat">
      <div className="mb-3 flex items-center gap-2">
        <button
          type="button"
          onClick={() => c.setPastChatId(null)}
          className="inline-flex items-center gap-0.5 text-[12px] font-medium text-primary hover:underline focus-visible:outline-2 focus-visible:outline-ring"
          data-testid="copilot-back"
        >
          <ChevronLeft className="size-3.5" aria-hidden />
          {t("copilot.previous.back")}
        </button>
        <Chip tone="muted" className="ml-auto">
          <Lock className="size-3" aria-hidden />
          {t("copilot.previous.readOnly")}
        </Chip>
      </div>
      <QueryView query={chat} compact loading={<LoadingBlock rows={4} />}>
        {(d) => (
          <div className="space-y-5">
            <p className="tabular text-[11px] text-muted-foreground">
              {t("copilot.previous.started", { when: formatWhen(d.started_at) })}
            </p>
            {d.turns.map((turn) => {
              const reply = pastReply(turn, c.caseId);
              return (
                <article
                  key={turn.message_id}
                  className="space-y-2"
                  data-testid="copilot-past-turn"
                >
                  <Question text={turn.question} />
                  {reply ? (
                    <CopilotAnswer reply={reply} caseId={c.caseId} />
                  ) : (
                    <p
                      className="rounded border border-border bg-surface px-3 py-2 text-[12px] text-muted-foreground"
                      data-testid="copilot-past-failed"
                    >
                      {turn.message || t("copilot.previous.failedTurn")}
                    </p>
                  )}
                </article>
              );
            })}
          </div>
        )}
      </QueryView>
    </div>
  );
}
