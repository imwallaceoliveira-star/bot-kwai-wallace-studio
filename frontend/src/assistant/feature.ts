export type AssistantLabConfig = {
  enabled: boolean;
  storage_ready: boolean;
  phase: string;
  version: string;
};

export const ASSISTANT_LAB_CONFIG_ENDPOINT = '/api/assistant-lab/config';
