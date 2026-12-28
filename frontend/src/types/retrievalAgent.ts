/** Bodies of the two agent routes. All texts come from a model or a document, so none of them is trusted. */

export interface AgentStep {
  /** `search_text`, `query_tables`, `write_answer`, `unknown_tool`, or something newer than this UI. */
  action: string;
  reason: string | null;
  status: 'running' | 'done' | 'failed';
  result_count: number | null;
  document_count: number | null;
}

export interface AgentPending {
  query_id: string;
  status: 'pending';
  agent_trace?: AgentStep[];
}

export interface AgentPassage {
  document_id: string | null;
  document_name: string | null;
  text: string | null;
}

export interface VectorResult {
  source: 'vector';
  data: AgentPassage[];
}

export interface SqlResult {
  source: 'sql';
  data: { columns: string[]; rows: unknown[][] };
  metadata: { statement: string };
}

export interface CitedDocument {
  document_id: string;
  document_name: string | null;
}

export interface AgentResult {
  status: 'success' | 'partial' | 'error';
  /** In milliseconds. */
  execution_time: number;
  generated_text: string | null;
  results: Array<VectorResult | SqlResult>;
  additional_info: { notes: string[]; agent_trace: AgentStep[]; cited_documents: CitedDocument[] };
}
