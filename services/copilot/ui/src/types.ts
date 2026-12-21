/** Everything the panel shows comes from here: the host application supplies the wording. */
export interface ChatLabels {
  title: string;
  placeholder: string;
  send: string;
  newConversation: string;
  close: string;
  copy: string;
  copied: string;
  /** A line under the message box, for example how to send and how to start a new line. */
  hint: string;
  /** Shown above an empty conversation; without it the suggestions stand alone. */
  intro?: string;
  /** Heading over the suggested first questions; without it they are listed bare. */
  startingActions?: string;
  /** A note under the suggestions on what the answers rest on: a heading and its text. */
  groundingTitle?: string;
  grounding?: string;
  thinking: string;
  sources: string;
  /** Table header per column key the service returns; an unlisted key is shown as it comes. */
  columns: Record<string, string>;
  /** The card that asks the user to confirm an action before it runs. */
  action: {
    /** Label per field key the service returns (for example to, subject, body); an unlisted key is shown as it comes. */
    fields: Record<string, string>;
    confirm: string;
    cancel: string;
    working: string;
  };
  /** The "+" beside the message box that narrows the conversation to one item (for example a document). */
  attach?: {
    /** The button's accessible name. */
    open: string;
    /** Heading of the list to choose from. */
    title: string;
    /** The chosen item's remove button. */
    remove: string;
    /** Shown in the list when there is nothing to choose. */
    empty: string;
    /** Before the chosen item's name, above the message box. */
    chosen: string;
  };
  /** The accessible name of a page reference that opens the page; "{page}" is filled. */
  openPage?: string;
  /** Words shown for values the service returns (compared in lower case), for example a status. */
  values?: Record<string, string>;
  errors: {
    signedOut: string;
    unavailable: string;
    network: string;
    tooLong: string;
    notDone: string;
  };
}

export type Terminal = "answer" | "ask_user" | "cannot_do" | "confirm";

/** An action waiting for the user: the values to check and the id it is confirmed under. */
export interface PendingAction {
  id: string;
  fields: Record<string, string>;
}

export interface SourceRef {
  tool: string;
  fetched_at: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  terminal?: Terminal;
  columns?: string[];
  rows?: Record<string, string>[];
  sources?: SourceRef[];
  /** How to show the text: as a message preview ("draft") or plainly. */
  format?: "text" | "table" | "draft";
  /** Next steps offered under the answer; only the latest message shows them. */
  followUps?: string[];
  /** The message reports an action that has run. */
  done?: boolean;
}

export type ErrorKey = keyof ChatLabels["errors"];

export interface TurnResult {
  session_id: string;
  terminal: Terminal;
  text: string;
  columns: string[];
  rows: Record<string, string>[];
  sources: SourceRef[];
  action: PendingAction | null;
  format: "text" | "table" | "draft";
  followUps: string[];
}

/** How a value is shown when it matches (compared in lower case): a coloured chip for a status word. */
export type Tone = "danger" | "warning" | "success" | "neutral";

/** One item the conversation can be narrowed to (for example one document of the case). */
export interface AttachOption {
  id: string;
  label: string;
  /** A second line, for example the pages. */
  detail?: string;
}

export interface AttachGroup {
  label: string;
  options: AttachOption[];
}

export interface SseEvent {
  event: string;
  data: unknown;
}
