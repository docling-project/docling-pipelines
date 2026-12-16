/**
 * @file Feature mapping tearsheet for the VectorDB operator.
 *
 * Owns the enrichment API call lifecycle. The tearsheet opens immediately;
 * a loading skeleton is shown while the API is in flight and replaced with
 * content once resolved. The parent panel is never blocked on loading.
 *
 * Existing-resource behaviour:
 * - Similarity and engine dropdowns are read-only when an existing resource is
 *   selected and `stored_resource_metadata` carries those values.
 * - The index type / algorithm is read-only when `stored_resource_metadata.index_type`
 *   is known, and hidden (left unchanged in the saved config) when it is not.
 * - An info notification explains the read-only constraint to the user.
 * - The "Create new" name input is hidden when an existing resource is selected.
 * - New resource name validation: must start with a letter or underscore;
 *   only letters, numbers, and underscores are allowed.
 * - Unsupported resource: the Save button is disabled and the mappings table
 *   is replaced with an error empty state, unless the mapping itself can be repaired.
 */

import React, { useState, useMemo, useEffect, useCallback, useId } from 'react';
import { useIntl } from 'react-intl';
import { useThemeElement } from '@/contexts';
import {
  Checkbox,
  ComboBox,
  DataTableSkeleton,
  Dropdown,
  InlineNotification,
  Loading,
  TextInput,
  TextInputSkeleton,
  Tooltip,
} from '@carbon/react';
import { ErrorEmptyState } from '@carbon/ibm-products';
import { Tearsheet } from '@carbon/ibm-products';
import type { FeatureMappingRow, FeatureMappingItem, VectorDBEnrichmentResult } from '@/types';
import {
  VECTOR_FEATURE_TYPES,
  getMilvusDefaultIndexType,
  getMilvusIndexTypeOptions,
  getMilvusMetricOptions,
  getOpenSearchAlgorithmOptions,
  type VectorDBApplicability,
} from '@/utils/vectordb';
import { enrichFlowFeaturesForNode } from './vectordb-enrichment';
import {
  DEFAULT_COLUMN_MAPPINGS,
  VECTORDB_LABELS,
  VECTORDB_PROVIDERS,
  omitProviderConfigKeys,
  type ProviderConfig,
} from './constants';
import { messages } from './VectorDBFeatureMappingTearsheet.messages';
import { VectorDBFeatureMappingTable } from './VectorDBFeatureMappingTable';
import { AddFeatureMappingModal } from './AddFeatureMappingModal';
import styles from './VectorDB.module.scss';

const { CREATE_NEW } = VECTORDB_LABELS;

/** Delay before the BM25 tooltip opens on pointer hover. */
const SPARSE_TOOLTIP_ENTER_DELAY_MS = 800;

/** Default rule for new resource names: a letter or underscore, then word characters. */
const NEW_RESOURCE_NAME_RE = /^[A-Za-z_]\w*$/;

interface VectorDBFeatureMappingTearsheetProps {
  open: boolean;
  onClose: () => void;
  onSave: (data: {
    resourceName: string;
    similarityMetric: string;
    engine: string;
    /** Index type / algorithm to persist; undefined leaves the saved value untouched. */
    indexType?: string;
    /** True when the index type changed and non-empty `index_parameters` must be removed. */
    clearIndexParameters?: boolean;
    /** True when the saved index type is one the backend rejects and must be removed from the config. */
    removeIndexType?: boolean;
    featureMappings: FeatureMappingRow[];
    addSparseVector: boolean;
  }) => void;
  /** Provider-specific config — keys, labels, defaults. No if/switch needed. */
  providerCfg: ProviderConfig;
  /** The active provider string (e.g. "opensearch" / "milvus") — passed to enrichment API. */
  provider: string;
  /** Previously saved index/collection name — pre-fills the selector on re-open. */
  savedResourceName: string;
  currentFeatureMappings: FeatureMappingRow[];
  /** Full Elyra pipeline JSON — passed to the enrichment API. */
  pipelineFlow: object;
  /** Elyra node ID of this vectordb node. */
  nodeId: string;
  /** Already-parsed provider_config object. */
  parsedProviderConfig: Record<string, unknown>;
  /** Saved sparse retrieval setting (Milvus sparse vectors / Weaviate BM25). */
  addSparseVector: boolean;
  /** Valid similarity values from operator metadata (space_type / metric_type). */
  vectorSimilarityOptions: string[];
  /** Saved similarity value from provider_config — pre-fills dropdown on re-open. */
  savedVectorSimilarity: string;
  /** Valid engine values from operator metadata (OpenSearch only). */
  engineOptions: string[];
  /** Saved engine from provider_config — pre-fills dropdown on re-open. */
  savedEngine: string;
  /** Valid index type / algorithm values from metadata; falls back to the provider defaults. */
  indexTypeValidValues?: string[];
  /** Default index type / algorithm from metadata; falls back to the provider default. */
  indexTypeDefault?: string;
  /** `applicability` block of the operator metadata for the active provider. */
  applicability?: VectorDBApplicability;
  /** When true, all editing controls are disabled and the footer is Close-only. */
  readOnly?: boolean;
  /** Permission tooltip explanation shown on disabled mutating controls. */
  readOnlyReason?: string | null;
}

/** Where the current index type came from; a `saved` value is never silently replaced. */
type IndexTypeOrigin = 'saved' | 'auto' | 'user';

/** True for a non-empty plain object (used for `index_parameters`). */
function isNonEmptyObject(value: unknown): boolean {
  return typeof value === 'object' && value !== null && Object.keys(value).length > 0;
}

/**
 * Derive the initial rows for the mappings table on tearsheet open.
 *
 * Priority:
 * 1. currentFeatureMappings (user's saved edits) when they exist — preserves
 *    column edits the user made on a previous save for the same resource.
 *    Descriptions and mandatory flags are enriched from available_features.
 * 2. API-returned feature_mappings when no saved mappings exist yet (first open).
 * 3. available_features keys as a last resort when API returns no mappings.
 */
function buildTableRows(
  enrichmentResult: VectorDBEnrichmentResult | null,
  currentFeatureMappings: FeatureMappingRow[]
): FeatureMappingItem[] {
  const availableFeatures = enrichmentResult?.available_features ?? {};
  const apiMappings = enrichmentResult?.feature_mappings ?? [];

  // Priority 1: user's previously saved mappings — use saved column values,
  // enrich descriptions and mandatory flags from the latest API response.
  if (currentFeatureMappings.length > 0) {
    return currentFeatureMappings.map(({ feature_name, mapped_column_name }) => ({
      feature: feature_name,
      description: availableFeatures[feature_name]?.description ?? '',
      column: mapped_column_name || (DEFAULT_COLUMN_MAPPINGS[feature_name] ?? feature_name),
      isMandatory: availableFeatures[feature_name]?.mandatory_for_vector_db ?? false,
    }));
  }

  // Priority 2: API-returned mappings (first open, no saved mappings yet).
  if (apiMappings.length > 0) {
    return apiMappings.map(({ feature_name, mapped_column_name }) => ({
      feature: feature_name,
      description: availableFeatures[feature_name]?.description ?? '',
      column: mapped_column_name || (DEFAULT_COLUMN_MAPPINGS[feature_name] ?? feature_name),
      isMandatory: availableFeatures[feature_name]?.mandatory_for_vector_db ?? false,
    }));
  }

  // Priority 3: available_features keys with default column names.
  const featureKeys = Object.keys(availableFeatures);
  if (featureKeys.length > 0) {
    return featureKeys.map((name) => ({
      feature: name,
      description: availableFeatures[name]?.description ?? '',
      column: DEFAULT_COLUMN_MAPPINGS[name] ?? name,
      isMandatory: availableFeatures[name]?.mandatory_for_vector_db ?? false,
    }));
  }

  return [];
}

function serializeFeatureMappings(rows: FeatureMappingItem[]): FeatureMappingRow[] {
  return rows.flatMap(({ feature, column, isMandatory }) => {
    const mappedColumn = column.trim();
    return mappedColumn
      ? [{ feature_name: feature, mapped_column_name: mappedColumn, is_mandatory: isMandatory }]
      : [];
  });
}

export function VectorDBFeatureMappingTearsheet({
  open,
  onClose,
  onSave,
  providerCfg,
  provider,
  savedResourceName,
  currentFeatureMappings,
  pipelineFlow,
  nodeId,
  parsedProviderConfig,
  vectorSimilarityOptions,
  savedVectorSimilarity,
  engineOptions,
  savedEngine,
  addSparseVector,
  indexTypeValidValues,
  indexTypeDefault,
  applicability,
  readOnly = false,
  readOnlyReason = null,
}: VectorDBFeatureMappingTearsheetProps): React.JSX.Element {
  const intl = useIntl();
  const portalTarget = useThemeElement();
  const {
    resourceLabel,
    resourceNameKey,
    indexTypeLabel,
    hasEngine,
  } = providerCfg;
  const similarityLabel = intl.formatMessage(providerCfg.similarityLabel);
  // Weaviate index settings live in Advanced JSON, not in the tearsheet.
  const managesIndexType = !providerCfg.advancedOnlyKeys.includes(providerCfg.indexTypeKey);
  // Undefined (not the metadata default) when the flow never set one, so a saved value
  // can be told apart from an automatic default.
  const rawSavedIndexType = managesIndexType ? parsedProviderConfig[providerCfg.indexTypeKey] : undefined;
  const savedIndexType =
    typeof rawSavedIndexType === 'string' && rawSavedIndexType !== '' ? rawSavedIndexType : undefined;
  const validIndexTypes = indexTypeValidValues ?? providerCfg.defaultIndexTypeValues;
  const metadataIndexTypeDefault = indexTypeDefault ?? providerCfg.defaultIndexType;

  const similarityMetricLabels: Record<string, string> = {
    dot: intl.formatMessage(messages.metricDot),
    'l2-squared': intl.formatMessage(messages.metricL2Squared),
    manhattan: intl.formatMessage(messages.metricManhattan),
    hamming: intl.formatMessage(messages.metricHamming),
    l2: intl.formatMessage(messages.metricL2),
    L2: intl.formatMessage(messages.metricL2Milvus),
    cosine: intl.formatMessage(messages.metricCosine),
    COSINE: intl.formatMessage(messages.metricCosine),
    inner_product: intl.formatMessage(messages.metricInnerProduct),
    IP: intl.formatMessage(messages.metricIPMilvus),
    BM25: intl.formatMessage(messages.metricBM25),
    HAMMING: intl.formatMessage(messages.metricHamming),
    JACCARD: intl.formatMessage(messages.metricJaccard),
  };

  const engineOptionLabels: Record<string, string> = {
    faiss: intl.formatMessage(messages.engineFaiss),
    lucene: intl.formatMessage(messages.engineLucene),
    nmslib: intl.formatMessage(messages.engineNmslib),
    jvector: intl.formatMessage(messages.engineJvector),
  };

  const { resourceNameValidation, resourceNameExample } = providerCfg;
  const sparseCheckboxId = useId();
  const sparseDescriptionId = `${sparseCheckboxId}-description`;

  /** Validate a proposed new resource name. Returns an error string or null. */
  const validateNewName = useCallback((name: string, existingNames: string[]): string | null => {
    const trimmed = name.trim();
    if (!trimmed) { return intl.formatMessage(messages.nameRequired); }
    if (resourceNameValidation) {
      if (!resourceNameValidation.pattern.test(trimmed)) {
        return intl.formatMessage(resourceNameValidation.error);
      }
    } else {
      if (!/^[A-Za-z_]/.test(trimmed)) { return intl.formatMessage(messages.nameMustStartWithLetter); }
      if (!NEW_RESOURCE_NAME_RE.test(trimmed)) { return intl.formatMessage(messages.nameOnlyLettersNumbersUnderscores); }
    }
    if (existingNames.includes(trimmed)) { return intl.formatMessage(messages.nameAlreadyExists, { name: trimmed }); }
    return null;
  }, [intl, resourceNameValidation]);

  // ── Enrichment state — owned here, not in the parent panel ──
  const [loading, setLoading] = useState(false);
  // Separate from `loading`: true only while re-enriching after resource selection.
  // Controls keep showing while only the table area skeleton is active.
  const [loadingMappings, setLoadingMappings] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [enrichmentResult, setEnrichmentResult] = useState<VectorDBEnrichmentResult | null>(null);
  // Provider error from the last refresh; the previously enriched state is kept.
  const [refreshError, setRefreshError] = useState<string | null>(null);

  // ── Form state ──
  const [selectedResource, setSelectedResource] = useState<string>(CREATE_NEW);
  const [newResourceName, setNewResourceName] = useState<string>('');
  const [newNameError, setNewNameError] = useState<string | null>(intl.formatMessage(messages.nameRequired));
  const [resourceNameEdited, setResourceNameEdited] = useState<boolean>(true);
  const [similarityMetric, setSimilarityMetric] = useState<string>(savedVectorSimilarity);
  const [engine, setEngine] = useState<string>(savedEngine);
  const [indexType, setIndexType] = useState<string>(savedIndexType ?? '');
  const [indexTypeOrigin, setIndexTypeOrigin] = useState<IndexTypeOrigin>(savedIndexType ? 'saved' : 'auto');
  const [submitted, setSubmitted] = useState<boolean>(false);
  const [isAddModalOpen, setIsAddModalOpen] = useState<boolean>(false);
  const [tableRows, setTableRows] = useState<FeatureMappingItem[]>([]);
  const [sparseVectorEnabled, setSparseVectorEnabled] = useState<boolean>(addSparseVector);

  // Cancellation token for in-flight API calls — incremented on each new call
  // so stale responses from superseded requests are discarded.
  const runRef = React.useRef(0);

  // Collection and sparse flag the displayed mappings were enriched for; restored together on a failed refresh.
  const enrichedRef = React.useRef<{ resource: string; sparse: boolean }>({
    resource: CREATE_NEW,
    sparse: addSparseVector,
  });
  // Rollback and provider error handling apply to Weaviate only.
  const isWeaviate = provider === VECTORDB_PROVIDERS.WEAVIATE;
  const restoreEnriched = (): void => {
    if (!isWeaviate) { return; }
    setSelectedResource(enrichedRef.current.resource);
    setSparseVectorEnabled(enrichedRef.current.sparse);
  };

  // Fire the enrichment API whenever the tearsheet opens.
  // The tearsheet opens immediately; the loading skeleton renders inside it.
  useEffect(() => {
    if (!open) { return undefined; }

    const token = ++runRef.current;

    const run = async (): Promise<void> => {
      setLoading(true);
      setLoadingMappings(false);
      setLoadError(null);
      setRefreshError(null);
      setEnrichmentResult(null);

      try {
        // Pass savedResourceName so the backend returns stored_resource_metadata
        // (vector_similarity, dimension_size) for the already-saved resource.
        // Pass undefined when creating new (empty savedResourceName) so the backend
        // returns defaults instead.
        // Weaviate reopens with the saved BM25 flag and mappings as a pair.
        if (isWeaviate) { setSparseVectorEnabled(addSparseVector); }
        const result = await enrichFlowFeaturesForNode(
          pipelineFlow, nodeId, provider, parsedProviderConfig, resourceNameKey,
          savedResourceName || undefined,
          isWeaviate ? addSparseVector : sparseVectorEnabled,
          isWeaviate && savedResourceName ? currentFeatureMappings : undefined
        );
        if (runRef.current !== token) { return; }
        setEnrichmentResult(result);

        // Initialise form state from the API response.
        const availableResources = result?.available_resources ?? [];
        const storedMeta = result?.stored_resource_metadata;
        const isCreateNew = !availableResources.includes(savedResourceName);

        enrichedRef.current = { resource: isCreateNew ? CREATE_NEW : savedResourceName, sparse: addSparseVector };
        setSelectedResource(enrichedRef.current.resource);
        setNewResourceName(isCreateNew ? savedResourceName : '');
        setNewNameError(validateNewName(isCreateNew ? savedResourceName : '', availableResources));
        setResourceNameEdited(true);
        setSimilarityMetric(storedMeta?.vector_similarity ?? savedVectorSimilarity);
        setEngine(savedEngine);
        setIndexType(savedIndexType ?? '');
        setIndexTypeOrigin(savedIndexType ? 'saved' : 'auto');
        setSubmitted(false);
        setIsAddModalOpen(false);
        if (!isWeaviate) { setSparseVectorEnabled(addSparseVector); }
        // Weaviate enrichment sees the saved mappings and can complete a missing BM25 row.
        const hasEnrichedSavedMappings = isWeaviate && addSparseVector && savedResourceName && result?.feature_mappings.length;
        setTableRows(buildTableRows(result, hasEnrichedSavedMappings ? [] : currentFeatureMappings));
      } catch {
        if (runRef.current !== token) { return; }
        setLoadError(intl.formatMessage(messages.loadResourcesError));
        // Still show the tearsheet with last-saved mappings so the user is not blocked.
        enrichedRef.current = { resource: savedResourceName ? savedResourceName : CREATE_NEW, sparse: addSparseVector };
        setSelectedResource(enrichedRef.current.resource);
        setNewResourceName('');
        setTableRows(buildTableRows(null, currentFeatureMappings));
      } finally {
        if (runRef.current === token) { setLoading(false); }
      }
    };

    void run();
    return () => { runRef.current += 1; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]); // re-runs only when the tearsheet opens/closes

  const availableResources = enrichmentResult?.available_resources ?? [];
  const storedMeta = enrichmentResult?.stored_resource_metadata;
  // Memoized so the object reference is stable — the `?? {}` creates a new identity
  // when enrichmentResult is null, which would cause effectiveSimilarityOptions to recompute.
  const availableFeatures = useMemo(
    () => enrichmentResult?.available_features ?? {},
    [enrichmentResult]
  );

  const isCreateNew = selectedResource === CREATE_NEW;
  const supportedResource = enrichmentResult?.is_docpipe_supported_resource;
  const hasMappingError = isWeaviate && !isCreateNew && supportedResource?.mapping_error === true;

  const restoreAfterFailedRefresh = (result: VectorDBEnrichmentResult | null): boolean => {
    if (!isWeaviate) { return false; }
    const error = result?.is_docpipe_supported_resource.error;
    if (!error && (result || !hasMappingError)) { return false; }

    // Keep the last enriched collection and mappings instead of saving over them.
    restoreEnriched();
    if (error) {
      setRefreshError(error);
    } else {
      setLoadError(intl.formatMessage(messages.reloadMappingsError));
    }
    return true;
  };

  const effectiveResourceName = isCreateNew
    ? newResourceName.trim()
    : selectedResource;

  // Similarity and engine are locked for existing resources when the backend
  // already knows those values (they were set at index/collection creation time).
  const isConfigReadOnly = !isCreateNew && Boolean(storedMeta?.vector_similarity);

  // ── Index type / algorithm ──
  // Feature types decide which index families apply. Available features are included so the
  // options stay stable while rows are added or removed.
  const featureTypes = useMemo(() => {
    const types = new Set<string>();
    tableRows.forEach((r) => {
      const type = availableFeatures[r.feature]?.type;
      if (type) { types.add(type); }
    });
    Object.values(availableFeatures).forEach((f) => {
      if (f?.type) { types.add(f.type); }
    });
    return [...types];
  }, [availableFeatures, tableRows]);

  const mappedFeatureTypes = useMemo(
    () => new Set(tableRows.map((r) => availableFeatures[r.feature]?.type)),
    [availableFeatures, tableRows]
  );
  const hasMixedVectorFeatures =
    managesIndexType &&
    !hasEngine &&
    mappedFeatureTypes.has(VECTOR_FEATURE_TYPES.DENSE) &&
    mappedFeatureTypes.has(VECTOR_FEATURE_TYPES.BINARY);

  const rawAuthType = parsedProviderConfig.auth_type;
  const authType = typeof rawAuthType === 'string' ? rawAuthType : undefined;
  const rawVectorMode = parsedProviderConfig.vector_mode;
  const vectorMode = typeof rawVectorMode === 'string' ? rawVectorMode : undefined;

  const indexTypeOptions = useMemo(
    () => {
      if (!managesIndexType) { return []; }
      return hasEngine
        ? getOpenSearchAlgorithmOptions(engine, applicability, validIndexTypes)
        : getMilvusIndexTypeOptions({
            applicability, authType, featureTypes, vectorMode, validValues: validIndexTypes,
          });
    },
    [applicability, authType, engine, featureTypes, hasEngine, managesIndexType, validIndexTypes, vectorMode]
  );

  const defaultIndexType = hasEngine
    ? (indexTypeOptions.includes(metadataIndexTypeDefault) ? metadataIndexTypeDefault : (indexTypeOptions[0] ?? ''))
    : getMilvusDefaultIndexType(indexTypeOptions, metadataIndexTypeDefault, authType, applicability);

  // A saved value is kept even when it is not offered (shown as invalid, never dropped);
  // an auto or user-chosen value that is no longer offered is replaced (see fallback below).
  const keepsCurrentIndexType =
    indexType !== '' && (indexTypeOrigin === 'saved' || indexTypeOptions.includes(indexType));
  // Before any user choice the metadata default is preselected; once the user has chosen a value that a
  // context change makes unavailable, the selection resets to the first offered option.
  const fallbackIndexType = indexTypeOrigin === 'user' ? (indexTypeOptions[0] ?? '') : defaultIndexType;
  const newResourceIndexType = keepsCurrentIndexType ? indexType : fallbackIndexType;
  const storedIndexType = storedMeta?.index_type ?? null;
  const effectiveIndexType = managesIndexType ? (isCreateNew ? newResourceIndexType : (storedIndexType ?? '')) : '';
  const isIndexTypeInvalid =
    isCreateNew && effectiveIndexType !== '' && !indexTypeOptions.includes(effectiveIndexType);

  const effectiveSimilarityOptions = useMemo(() => {
    if (provider !== VECTORDB_PROVIDERS.MILVUS) {
      return vectorSimilarityOptions;
    }
    return getMilvusMetricOptions({
      applicability,
      // An unoffered (invalid) index type must not drive the metrics; fall back to provider_config.
      indexType: effectiveIndexType && !isIndexTypeInvalid ? effectiveIndexType : undefined,
      providerConfig: parsedProviderConfig,
      featureTypes,
      sparseEnabled: sparseVectorEnabled,
      validValues: vectorSimilarityOptions,
    });
  }, [
    applicability, effectiveIndexType, featureTypes, isIndexTypeInvalid, parsedProviderConfig,
    provider, sparseVectorEnabled, vectorSimilarityOptions,
  ]);

  // index_parameters belong to the previous index type; changing the type invalidates them.
  const baselineIndexType = savedIndexType ?? metadataIndexTypeDefault;
  const indexTypeChangedByUser =
    managesIndexType && isCreateNew && indexTypeOrigin === 'user' && effectiveIndexType !== baselineIndexType;
  // An existing resource keeps its real index, so a saved value the backend no longer accepts at all
  // (for example a legacy SPARSE_* index_type) cannot be fixed with the read-only control. It is removed on
  // save, with a visible notice, so the flow can validate again.
  const removeLegacyIndexType =
    !isCreateNew && savedIndexType !== undefined && !validIndexTypes.includes(savedIndexType);
  const hasIndexParameters = isNonEmptyObject(parsedProviderConfig.index_parameters);
  const clearIndexParameters = indexTypeChangedByUser && hasIndexParameters;

  const indexTypeLabelByKey: Record<string, string> = {
    algorithm: intl.formatMessage(messages.algorithmLabel),
    index_type: intl.formatMessage(messages.indexTypeLabel),
  };
  const localizedIndexTypeLabel = indexTypeLabelByKey[providerCfg.indexTypeKey] ?? indexTypeLabel;

  useEffect(() => {
    if (isCreateNew && effectiveSimilarityOptions.length > 0 && !effectiveSimilarityOptions.includes(similarityMetric)) {
      setSimilarityMetric(effectiveSimilarityOptions[0] ?? '');
    }
  }, [effectiveSimilarityOptions, isCreateNew, similarityMetric]);

  const handleResourceChange = ({ selectedItem }: { selectedItem?: string | null }): void => {
    if (readOnly) { return; }
    const selectedResourceName = selectedItem ?? CREATE_NEW;
    // Re-selecting the current resource (a programmatic restore) must not refetch.
    if (isWeaviate && selectedResourceName === selectedResource) { return; }
    setSelectedResource(selectedResourceName);
    setLoadError(null);
    setRefreshError(null);

    // Strip all resource-specific keys from provider_config before sending —
    // these are saved state and must not bleed into the API call for a different
    // resource (or for create-new). Uses providerCfg.resourceSpecificKeys so
    // no hardcoded key names live in this component.
    const baseConfig = omitProviderConfigKeys(parsedProviderConfig, providerCfg.resourceSpecificKeys);

    const token = ++runRef.current;

    // When creating new: omit the resource name so the backend returns generic
    // defaults. When selecting existing: pass the name so the backend returns
    // stored_resource_metadata and feature_mappings for that specific resource.
    const resourceArg = selectedResourceName === CREATE_NEW ? undefined : selectedResourceName;

    const fetchOnResourceChange = async (): Promise<void> => {
      setLoadingMappings(true);
      try {
        const result = await enrichFlowFeaturesForNode(
          pipelineFlow, nodeId, provider, baseConfig, resourceNameKey, resourceArg,
          sparseVectorEnabled
        );
        if (runRef.current !== token || restoreAfterFailedRefresh(result)) { return; }
        enrichedRef.current = { resource: selectedResourceName, sparse: sparseVectorEnabled };
        setEnrichmentResult(result);
        // For existing resources use the stored similarity; for new ones reset to the saved default.
        const freshMeta = result?.stored_resource_metadata;
        const nextSimilarity = resourceArg
          ? (freshMeta?.vector_similarity ?? savedVectorSimilarity)
          : savedVectorSimilarity;
        setSimilarityMetric(nextSimilarity);
        setEngine(savedEngine);
        setIndexType(savedIndexType ?? '');
        setIndexTypeOrigin(savedIndexType ? 'saved' : 'auto');
        // Always drive rows from the API response when the user switches resource —
        // passing currentFeatureMappings would bleed saved column values from a previously
        // configured resource into the new selection (including switching to "Create new").
        setTableRows(buildTableRows(result, []));
      } catch {
        if (runRef.current !== token) { return; }
        restoreEnriched();
        setLoadError(
          resourceArg
            ? intl.formatMessage(messages.loadResourceDetailsError)
            : intl.formatMessage(messages.loadNewResourceMappingsError)
        );
      } finally {
        if (runRef.current === token) { setLoadingMappings(false); }
      }
    };

    void fetchOnResourceChange();
  };

  /**
   * Change the engine and reset the algorithm when the new engine does not allow it
   * (an invalid saved value is also replaced here because the user is actively editing).
   */
  const handleEngineChange = (nextEngine: string): void => {
    if (readOnly) { return; }
    setEngine(nextEngine);
    if (!hasEngine) { return; }
    const nextOptions = getOpenSearchAlgorithmOptions(nextEngine, applicability, validIndexTypes);
    if (effectiveIndexType !== '' && !nextOptions.includes(effectiveIndexType)) {
      setIndexType('');
      setIndexTypeOrigin('auto');
    }
  };

  const handleNewNameChange = (e: React.ChangeEvent<HTMLInputElement>): void => {
    if (readOnly) { return; }
    const val = e.target.value;
    setNewResourceName(val);
    setResourceNameEdited(true);
    setNewNameError(validateNewName(val, availableResources));
  };

  const handleColumnChange = (featureName: string, column: string): void => {
    if (readOnly) { return; }
    setTableRows((prev) =>
      prev.map((row) => (row.feature === featureName ? { ...row, column } : row))
    );
  };

  const handleRemoveSelected = (featureNames: string[]): void => {
    if (readOnly) { return; }
    setTableRows((prev) =>
      prev.filter((row) => row.isMandatory || !featureNames.includes(row.feature))
    );
  };

  const handleAddFeature = (feature: string, column: string): void => {
    if (readOnly) { return; }
    const isMandatory = availableFeatures[feature]?.mandatory_for_vector_db ?? false;
    const description = availableFeatures[feature]?.description ?? '';
    setTableRows((prev) => [
      ...prev,
      { feature, description, column, isMandatory },
    ]);
  };

  const handleSparseVectorChange = (_evt: React.ChangeEvent<HTMLInputElement>, { checked }: { checked: boolean }): void => {
    if (readOnly) { return; }
    setSparseVectorEnabled(checked);
    setLoadError(null);
    setRefreshError(null);

    const baseConfig = omitProviderConfigKeys(parsedProviderConfig, providerCfg.resourceSpecificKeys);
    const requestedResource = selectedResource;
    const resourceArg = isCreateNew ? undefined : selectedResource;
    // A pending collection switch can still have rows from the previous collection.
    const mappingContext = isWeaviate && resourceArg && enrichedRef.current.resource === requestedResource
      ? serializeFeatureMappings(tableRows)
      : undefined;

    const token = ++runRef.current;

    const fetchOnSparseToggle = async (): Promise<void> => {
      setLoadingMappings(true);
      try {
        const result = await enrichFlowFeaturesForNode(
          pipelineFlow, nodeId, provider, baseConfig, resourceNameKey, resourceArg, checked, mappingContext
        );
        if (runRef.current !== token || restoreAfterFailedRefresh(result)) { return; }
        const previousResource = enrichedRef.current.resource;
        enrichedRef.current = { resource: requestedResource, sparse: checked };
        setEnrichmentResult(result);
        if (isWeaviate) {
          // Keep the saved metric consistent with the displayed collection; a Create new
          // choice is kept unless the rows last came from another collection.
          if (resourceArg) {
            setSimilarityMetric(result?.stored_resource_metadata?.vector_similarity ?? savedVectorSimilarity);
            setEngine(savedEngine);
          } else if (previousResource !== CREATE_NEW) {
            setSimilarityMetric(savedVectorSimilarity);
            setEngine(savedEngine);
          }
        }
        setTableRows(buildTableRows(result, []));
      } catch {
        if (runRef.current !== token) { return; }
        restoreEnriched();
        setLoadError(intl.formatMessage(messages.reloadMappingsError));
      } finally {
        if (runRef.current === token) { setLoadingMappings(false); }
      }
    };

    void fetchOnSparseToggle();
  };

  // A provider-reported failure is not an unsupported resource.
  const enrichmentError = supportedResource?.error;
  const isUnsupported =
    !isCreateNew &&
    supportedResource?.supported === false &&
    !enrichmentError &&
    !hasMappingError;

  // A resource unsupported only while sparse retrieval is off keeps the control that enables it.
  const showSparseOption =
    providerCfg.supportsSparse && (!isUnsupported || supportedResource?.sparse_eligible === true);
  const sparseOptionLabel =
    providerCfg.sparseLabel === 'bm25'
      ? intl.formatMessage(messages.bm25Label)
      : intl.formatMessage(messages.sparseVectorLabel);
  const providerError = refreshError ?? enrichmentError;
  const mappingReason = supportedResource?.reason?.trim();
  const mappingError = hasMappingError
    ? mappingReason
      ? intl.formatMessage(messages.mappingError, { reason: mappingReason })
      : intl.formatMessage(messages.mappingErrorWithoutReason)
    : null;
  const displayedError =
    loadError ??
    (providerError ? intl.formatMessage(messages.enrichmentFailed, { reason: providerError }) : null) ??
    mappingError;

  // newNameError only blocks save when we are in "Create new" mode — it holds
  // stale validation state when the user switches to an existing resource.
  const canSave =
    !loading &&
    !loadingMappings &&
    Boolean(effectiveResourceName) &&
    (!isCreateNew || !newNameError) &&
    !isIndexTypeInvalid &&
    !isUnsupported &&
    !enrichmentError;

  /**
   * Index type / algorithm control:
   * - new resource: editable Dropdown (invalid state for an unoffered saved value)
   * - existing resource with a stored value: disabled TextInput
   * - existing resource with no stored value: hidden, the saved value is left unchanged
   */
  const renderIndexTypeField = (): React.JSX.Element | null => {
    if (!managesIndexType) { return null; }
    if (loadingMappings && !isCreateNew) {
      return <TextInputSkeleton hideLabel />;
    }
    if (isCreateNew) {
      return (
        <Dropdown
          id="index-type-select"
          titleText={localizedIndexTypeLabel}
          label={intl.formatMessage(messages.selectIndexType, {
            index_type_label: localizedIndexTypeLabel.toLowerCase(),
          })}
          items={indexTypeOptions.includes(effectiveIndexType) || effectiveIndexType === ''
            ? indexTypeOptions
            : [effectiveIndexType, ...indexTypeOptions]}
          selectedItem={effectiveIndexType || null}
          disabled={readOnly}
          invalid={isIndexTypeInvalid}
          invalidText={intl.formatMessage(messages.indexTypeInvalid, {
            value: effectiveIndexType,
            index_type_label: localizedIndexTypeLabel.toLowerCase(),
          })}
          onChange={({ selectedItem }: { selectedItem?: string | null }) => {
            if (readOnly) { return; }
            if (selectedItem) {
              setIndexType(selectedItem);
              setIndexTypeOrigin('user');
            }
          }}
        />
      );
    }
    if (storedIndexType) {
      return (
        <TextInput
          id="index-type-readonly"
          labelText={localizedIndexTypeLabel}
          value={storedIndexType}
          disabled
        />
      );
    }
    return null;
  };

  const handleClose = (): void => {
    runRef.current += 1;
    onClose();
  };

  const handleSave = (): void => {
    if (readOnly) { return; }
    setSubmitted(true);
    if (!canSave) { return; }

    const save = (rows: FeatureMappingItem[]): void => {
      onSave({
        resourceName: effectiveResourceName,
        similarityMetric,
        engine,
        // Existing resources keep their saved value; only a new resource writes the selection.
        ...(isCreateNew && effectiveIndexType ? { indexType: effectiveIndexType } : {}),
        ...(clearIndexParameters ? { clearIndexParameters: true } : {}),
        ...(removeLegacyIndexType ? { removeIndexType: true } : {}),
        featureMappings: serializeFeatureMappings(rows),
        addSparseVector: sparseVectorEnabled,
      });
      handleClose();
    };
    if (!hasMappingError) {
      save(tableRows);
      return;
    }

    // Let the user repair the mapping in place, but only persist a confirmed repair.
    const baseConfig = omitProviderConfigKeys(parsedProviderConfig, providerCfg.resourceSpecificKeys);
    const token = ++runRef.current;
    const verifyMappings = async (): Promise<void> => {
      setLoadingMappings(true);
      setLoadError(null);
      setRefreshError(null);
      try {
        const result = await enrichFlowFeaturesForNode(
          pipelineFlow, nodeId, provider, baseConfig, resourceNameKey,
          effectiveResourceName, sparseVectorEnabled, serializeFeatureMappings(tableRows)
        );
        if (runRef.current !== token) { return; }
        if (result?.is_docpipe_supported_resource.supported === undefined) {
          setLoadError(intl.formatMessage(messages.reloadMappingsError));
        } else if (result.is_docpipe_supported_resource.error) {
          setRefreshError(result.is_docpipe_supported_resource.error);
        } else if (result.is_docpipe_supported_resource.supported) {
          // Do not turn an empty verification response into default column mappings.
          if (result.feature_mappings.length === 0) {
            setLoadError(intl.formatMessage(messages.reloadMappingsError));
          } else {
            save(buildTableRows(result, []));
          }
        } else {
          setEnrichmentResult(result);
        }
      } catch {
        if (runRef.current === token) { setLoadError(intl.formatMessage(messages.reloadMappingsError)); }
      } finally {
        if (runRef.current === token) { setLoadingMappings(false); }
      }
    };
    void verifyMappings();
  };

  const dropdownItems = [CREATE_NEW, ...availableResources];
  const alreadyMapped = useMemo(() => tableRows.map((r) => r.feature), [tableRows]);

  const unsupportedSubtitle =
    providerCfg.showsUnsupportedReason && supportedResource?.reason
      ? intl.formatMessage(messages.unsupportedReasonSubtitle, {
          resource_label: resourceLabel,
          reason: supportedResource.reason,
        })
      : resourceLabel === 'collection'
        ? intl.formatMessage(messages.unsupportedCollectionSubtitle, { resource_label: resourceLabel })
        : intl.formatMessage(messages.unsupportedIndexSubtitle, { resource_label: resourceLabel });

  const tearsheetTitle = readOnly
    ? intl.formatMessage(messages.viewTitle)
    : currentFeatureMappings.length > 0
      ? intl.formatMessage(messages.editTitle)
      : intl.formatMessage(messages.addTitle);

  const tearsheetActions = readOnly
    ? [
        {
          label: intl.formatMessage(messages.close),
          onClick: handleClose,
          kind: 'secondary' as const,
        },
      ]
    : [
        {
          label: intl.formatMessage(messages.save),
          onClick: handleSave,
          kind: 'primary' as const,
          disabled: !canSave,
        },
        {
          label: intl.formatMessage(messages.cancel),
          onClick: handleClose,
          kind: 'secondary' as const,
        },
      ];

  return (
    <Tearsheet
      open={open}
      title={tearsheetTitle}
      description={intl.formatMessage(messages.description, { resource_label: resourceLabel })}
      onClose={handleClose}
      portalTarget={portalTarget}
      actions={tearsheetActions}
    >
      <div className={styles.tearsheetForm}>
        {/* Full-body centered spinner while the enrichment API is in flight */}
        {loading && (
          <div className={styles.tearsheetLoadingCenter}>
            <Loading withOverlay={false} small={false} />
          </div>
        )}

        {!loading && (
          <>
            {/* API error — shown when enrichment fails; table still usable with saved data */}
            {displayedError && (
              <InlineNotification
                kind="error"
                title={intl.formatMessage(messages.errorTitle)}
                subtitle={displayedError}
                lowContrast
                hideCloseButton
              />
            )}

            {/* Parameters reset notice — index_parameters belong to the previous index type */}
            {clearIndexParameters && (
              <InlineNotification
                kind="warning"
                title={intl.formatMessage(messages.indexParametersResetNotice, {
                  index_type_label: localizedIndexTypeLabel.toLowerCase(),
                })}
                lowContrast
                hideCloseButton
              />
            )}

            {/* Saved index type the backend rejects: removed on save so the flow validates again */}
            {removeLegacyIndexType && (
              <InlineNotification
                kind="warning"
                title={intl.formatMessage(messages.legacyIndexTypeRemoved, {
                  value: savedIndexType,
                  index_type_label: localizedIndexTypeLabel.toLowerCase(),
                })}
                lowContrast
                hideCloseButton
              />
            )}

            {/* Mixed dense + binary collection: only one field uses the selected index */}
            {hasMixedVectorFeatures && !isUnsupported && (
              <InlineNotification
                kind="info"
                title={intl.formatMessage(messages.mixedVectorFeaturesNotice)}
                lowContrast
                hideCloseButton
              />
            )}

            {/* Read-only notice for existing resources */}
            {isConfigReadOnly && (
              <InlineNotification
                kind="info"
                title={intl.formatMessage(messages.readOnlyNotice, {
                  similarity_label: similarityLabel,
                  has_engine: String(hasEngine),
                  resource_label: resourceLabel,
                })}
                lowContrast
                hideCloseButton
              />
            )}

            {/* Controls row — ComboBox always present; remaining fields hidden when unsupported
                so the user can only select a different resource, not configure the broken one. */}
            <div className={styles.rowInputs}>
              <ComboBox
                id="resource-select"
                titleText={intl.formatMessage(messages.searchOrSelectResource, { resource_label: resourceLabel })}
                placeholder={intl.formatMessage(messages.searchOrSelectResource, { resource_label: resourceLabel })}
                items={dropdownItems}
                selectedItem={selectedResource}
                disabled={readOnly}
                onChange={handleResourceChange}
              />

              {/* New-name / similarity / engine / dimension — hidden for unsupported resources */}
              {!isUnsupported && (
                <>
                  {/* New-name input — only shown when creating a new resource */}
                  {isCreateNew && (
                    <TextInput
                      id="new-resource-name"
                      labelText={intl.formatMessage(messages.enterNewResourceName, { resource_label: resourceLabel })}
                      placeholder={
                        resourceNameExample
                          ? intl.formatMessage(messages.newResourceNameExamplePlaceholder, { example: resourceNameExample })
                          : intl.formatMessage(messages.newResourceNamePlaceholder, { resource_label: resourceLabel })
                      }
                      value={newResourceName}
                      disabled={readOnly}
                      invalid={(resourceNameEdited || submitted) && Boolean(newNameError)}
                      invalidText={newNameError ?? undefined}
                      onChange={handleNewNameChange}
                    />
                  )}

                  {/* Similarity/engine/dimension:
                      - loadingMappings → skeletons (API in flight after resource selection)
                      - isConfigReadOnly → disabled TextInputs (existing resource, values known)
                      - else            → editable Dropdowns (create new) */}
                  {loadingMappings && !isCreateNew ? (
                    <>
                      <TextInputSkeleton hideLabel />
                      {hasEngine && <TextInputSkeleton hideLabel />}
                    </>
                  ) : isConfigReadOnly ? (
                    <>
                      <TextInput
                        id="similarity-metric-readonly"
                        labelText={similarityLabel}
                        value={similarityMetricLabels[similarityMetric] ?? similarityMetric}
                        disabled
                      />
                      {hasEngine && (
                        <TextInput
                          id="engine-readonly"
                          labelText={intl.formatMessage(messages.engine)}
                          value={(engineOptionLabels[engine] ?? engine)}
                          disabled
                        />
                      )}
                      {storedMeta?.dimension_size !== null && storedMeta?.dimension_size !== undefined && (
                        <TextInput
                          id="dimension-size-readonly"
                          labelText={intl.formatMessage(messages.dimensionSize)}
                          value={String(storedMeta.dimension_size)}
                          disabled
                        />
                      )}
                    </>
                  ) : (
                    <>
                      <Dropdown
                        id="similarity-metric-select"
                        titleText={similarityLabel}
                        label={intl.formatMessage(messages.selectSimilarity, { similarity_label: similarityLabel.toLowerCase() })}
                        items={effectiveSimilarityOptions.map((v) => similarityMetricLabels[v] ?? v)}
                        selectedItem={similarityMetricLabels[similarityMetric] ?? similarityMetric}
                        disabled={readOnly || (isWeaviate && loadingMappings)}
                        onChange={({ selectedItem }: { selectedItem?: string | null }) => {
                          if (readOnly) { return; }
                          if (selectedItem) {
                            const value = effectiveSimilarityOptions.find(
                              (v) => (similarityMetricLabels[v] ?? v) === selectedItem
                            );
                            if (value) { setSimilarityMetric(value); }
                          }
                        }}
                      />
                      {hasEngine && (
                        <Dropdown
                          id="engine-select"
                          titleText={intl.formatMessage(messages.engine)}
                          label={intl.formatMessage(messages.selectEngine)}
                          items={engineOptions.map((v) => engineOptionLabels[v] ?? v)}
                          selectedItem={engineOptionLabels[engine] ?? engine}
                          disabled={readOnly}
                          onChange={({ selectedItem }: { selectedItem?: string | null }) => {
                            if (readOnly) { return; }
                            if (selectedItem) {
                              const value = engineOptions.find(
                                (v) => (engineOptionLabels[v] ?? v) === selectedItem
                              );
                              if (value) { handleEngineChange(value); }
                            }
                          }}
                        />
                      )}
                    </>
                  )}

                  {renderIndexTypeField()}
                </>
              )}
            </div>

            {/* Sparse retrieval toggle */}
            {showSparseOption && (
              <div className={styles.sparseVectorCheckbox}>
                {providerCfg.sparseTooltip ? (
                  // The hidden description gives assistive technology the tooltip text regardless of the hover delay.
                  <Tooltip
                    description={intl.formatMessage(providerCfg.sparseTooltip)}
                    enterDelayMs={SPARSE_TOOLTIP_ENTER_DELAY_MS}
                    closeOnActivation
                    align="bottom-start"
                    autoAlign
                  >
                    <div className={styles.sparseVectorCheckboxHover}>
                      <Checkbox
                        id={sparseCheckboxId}
                        labelText={sparseOptionLabel}
                        checked={sparseVectorEnabled}
                        disabled={readOnly}
                        onChange={handleSparseVectorChange}
                        aria-describedby={sparseDescriptionId}
                      />
                      <span id={sparseDescriptionId} className="cds--visually-hidden">
                        {intl.formatMessage(providerCfg.sparseTooltip)}
                      </span>
                    </div>
                  </Tooltip>
                ) : (
                  <Checkbox
                    id={sparseCheckboxId}
                    labelText={sparseOptionLabel}
                    checked={sparseVectorEnabled}
                    disabled={readOnly}
                    onChange={handleSparseVectorChange}
                  />
                )}
              </div>
            )}

            {/* Table area — skeleton while re-enriching after resource selection */}
            {loadingMappings ? (
              <DataTableSkeleton
                columnCount={3}
                rowCount={4}
                showHeader={false}
                showToolbar={false}
              />
            ) : isUnsupported ? (
              <div className={styles.emptyStateWrapper}>
                <ErrorEmptyState
                  title={intl.formatMessage(messages.unsupportedTitle, { resource_label: resourceLabel })}
                  subtitle={unsupportedSubtitle}
                />
              </div>
            ) : (
              <>
                <VectorDBFeatureMappingTable
                  rows={tableRows}
                  onColumnChange={handleColumnChange}
                  onRemoveSelected={handleRemoveSelected}
                  onAddClick={() => { if (!readOnly) { setIsAddModalOpen(true); } }}
                  readOnly={readOnly}
                  readOnlyReason={readOnlyReason}
                />

                {/* Add feature mapping modal — inside Tearsheet so Carbon stacks it correctly */}
                <AddFeatureMappingModal
                  open={isAddModalOpen}
                  availableFeatures={availableFeatures}
                  alreadyMapped={alreadyMapped}
                  onClose={() => { setIsAddModalOpen(false); }}
                  onAdd={handleAddFeature}
                  readOnly={readOnly}
                />
              </>
            )}
          </>
        )}
      </div>
    </Tearsheet>
  );
}
