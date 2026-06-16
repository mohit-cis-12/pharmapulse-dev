
export interface NewsSummary {
  id: string;
  type: string;
  title: string;
  originalText: string;
  summary: string;
  humanizedSummary?: string;
  structuredData: any;
  timestamp: string;
}

export interface WritingExample {
  id: string;
  content: string;
  sourceLabel: string;
}

export interface HumanizationTemplate {
  id: string;
  label: string;
  tone: string;
  sentenceStyle: string;
  transitionStyle: string;
  paragraphLength: 'short' | 'medium' | 'long';
  formalityLevel: 'formal' | 'semi-formal' | 'conversational';
  preferredVocabulary: string;
  avoidedVocabulary: string;
  writingExamples: WritingExample[];
  isDefault?: boolean;
}

export interface SummaryTemplate {
  id: string;
  label: string;
  structure: string;
  promptGuide?: string;
  promptMode?: 'system';
  isDefault?: boolean;
}

export interface ModelSettings {
  useLocalModel: boolean; // Retained for backwards compatibility
  provider?: 'gemini' | 'local' | 'openai' | 'deepseek';
  localEndpoint: string;
  localModelName: string;
  openAIApiKey?: string;
  openAIModelName?: string;
}

export interface UserProfile {
  name: string;
  role: string;
}

export interface DrugBackground {
  id: string;
  name: string;
  mechanism: string;
  indications: string;
  competitors: string;
  notes: string;
}
