/**
 * Operator -> configuration panel component map.
 *
 * Single source of truth for which operators have a registered configuration panel.
 * Used by CommonPropertiesPanel (to render) and panelState (to detect the placeholder state).
 *
 * To add a configuration panel for a new operator, create a component under
 * CustomPanels/<OperatorName>/ and add it to OPERATOR_PANEL_MAP below.
 */

import type { ComponentType } from 'react';
import { NodeOperator } from '@/constants/operators';
import type { ElyraController } from '@/types';
import {
  ACLPanelBody,
  AnnotationFilterPanelBody,
  BranchingPanelBody,
  ChunkerPanelBody,
  DocQualityPanelBody,
  DocumentClassifierPanelBody,
  DocumentSetPanelBody,
  EdedupPanelBody,
  EmbeddingsPanelBody,
  EntityCurationPanelBody,
  ExtractPanelBody,
  IngestSourcePanelBody,
  KeywordCountPanelBody,
  LanguageDetectPanelBody,
  MergingPanelBody,
  MlEnrichmentPanelBody,
  NoopPanelBody,
  PiiAndHapPanelBody,
  ReadabilityPanelBody,
  RedactionPanelBody,
  StorageOutputPanelBody,
  VectorDBPanelBody,
} from './CustomPanels';

export const OPERATOR_PANEL_MAP: Record<string, ComponentType<{ controller: ElyraController }>> = {
  [NodeOperator.INGEST_SOURCE]: IngestSourcePanelBody,
  [NodeOperator.EXTRACT]: ExtractPanelBody,
  [NodeOperator.CHUNKER]: ChunkerPanelBody,
  [NodeOperator.EMBEDDINGS]: EmbeddingsPanelBody,
  [NodeOperator.DOCUMENT_CLASSIFIER]: DocumentClassifierPanelBody,
  [NodeOperator.DOCUMENT_SET]: DocumentSetPanelBody,
  [NodeOperator.ML_ENRICHMENT]: MlEnrichmentPanelBody,
  [NodeOperator.LANG_DETECT]: LanguageDetectPanelBody,
  [NodeOperator.DOC_QUALITY]: DocQualityPanelBody,
  [NodeOperator.SQL_FILTER]: AnnotationFilterPanelBody,
  [NodeOperator.DEDUPLICATION]: EdedupPanelBody,
  [NodeOperator.REDACTION]: RedactionPanelBody,
  [NodeOperator.READABILITY]: ReadabilityPanelBody,
  [NodeOperator.ENTITY_CURATION]: EntityCurationPanelBody,
  [NodeOperator.VECTORDB]: VectorDBPanelBody,
  [NodeOperator.ACL_OPERATOR]: ACLPanelBody,
  [NodeOperator.NOOP]: NoopPanelBody,
  [NodeOperator.PII_AND_HAP_EXTRACT_REDACT]: PiiAndHapPanelBody,
  [NodeOperator.BRANCHING]: BranchingPanelBody,
  [NodeOperator.MERGING]: MergingPanelBody,
  [NodeOperator.STORAGE_OUTPUT]: StorageOutputPanelBody,
  [NodeOperator.KEYWORD_COUNT]: KeywordCountPanelBody,
};

/**
 * Returns whether a configuration panel is registered for the operator.
 */
export function hasRegisteredPanel(operatorName: string): boolean {
  return Object.prototype.hasOwnProperty.call(OPERATOR_PANEL_MAP, operatorName);
}
