/**
 * @file VectorDB operator properties panel body.
 *
 * Renders the configuration UI for a `vectordb` operator node on the canvas.
 *
 * **Data flow**:
 * - `useAppSelector(selectOperatorMetadata)` — reads operator metadata
 * - `controller.getAppData()` — reads nodeId and pipelineFlow
 * - `controller.getPropertyValue({ name })` — reads a saved node parameter
 * - `controller.updatePropertyValue({ name }, value)` — writes a node parameter
 *
 * **Feature mapping flow** (triggered when the user clicks "Add / Edit feature mappings"):
 * 1. Validate and parse the provider configuration textarea as JSON.
 * 2. Call `enrichFlowFeaturesForNode` with the live pipeline flow and provider configuration patch.
 * 3. Pass the returned `available_resources`, `feature_mappings`, and `available_features` to the tearsheet.
 *
 * **Mandatory flag resolution for the summary table**:
 * - Rows saved after the fix carry `is_mandatory` directly.
 * - Legacy rows (saved before `is_mandatory` existed) fall back to
 *   `nodeFeatureMap[nodeId].input_features[feature].mandatory_for_vector_db`
 *   because VectorDB produces no output features of its own — `mandatory_for_vector_db`
 *   is carried on the features flowing *into* the node (input_features).
 */

import type React from 'react';
import { useEffect, useMemo, useState } from 'react';
import { useIntl } from 'react-intl';
import { useAppSelector } from '@/hooks';
import { selectOperatorMetadata } from '@/selectors';
import { getRequiredParamValidator } from '@/utils/requiredParamValidation';
import { RequiredParamTooltip, VaultInput } from '@/components/common';
import { PermissionTooltip } from '@/components/common/PermissionTooltip';
import {
  Accordion,
  AccordionItem,
  Button,
  DefinitionTooltip,
  Dropdown,
  InlineNotification,
  TextArea,
  TextInput,
  Toggle,
} from '@carbon/react';
import { NoDataEmptyState } from '@carbon/ibm-products';
import type { ElyraAppData, ElyraController, FeatureMappingRow } from '@/types';
import { NodeOperator } from '@/constants/operators';
import { isValidJsonObject } from '@/utils/json';
import type { VectorDBApplicability } from '@/utils/vectordb';
import {
  DEFAULT_ENGINE_VALUES,
  VECTORDB_ATTRIBUTES as ATTR,
  VECTORDB_PROVIDERS,
  getProviderConfig,
} from './constants';
import { messages } from './VectorDB.messages';
import { clearProviderConfigResource, mergeProviderConfig } from './vectordb-save';
import {
  WEAVIATE_FIELD_IDS,
  WEAVIATE_TLS_ALERT_ID,
  WeaviateAuthFields,
  WeaviateConnectionFields,
  buildEnrichmentConfig,
  changedKeys,
  firstInvalidField,
  hasTlsError,
  isAuthenticationField,
  validateWeaviateConfig,
  visibleErrors,
} from './providers/weaviate';
import { VectorDBSummaryTable } from './VectorDBSummaryTable';
import { VectorDBFeatureMappingTearsheet } from './VectorDBFeatureMappingTearsheet';
import { ReadOnlyFieldValue } from '../shared';
import { usePropertiesPanelReadOnly } from '../../PropertiesPanelContext';
import common from '../../CommonPropertiesPanel.module.scss';
import styles from './VectorDB.module.scss';

/** Elements that can take keyboard focus inside a field wrapper. */
const FOCUSABLE_SELECTOR = 'input, button, select, textarea';

interface VectorDBPanelBodyProps {
  controller: ElyraController;
}

interface VectorDBEmptyStateProps {
  onAddClick: () => void;
  readOnly?: boolean;
  readOnlyReason?: string | null;
}

function VectorDBEmptyState({
  onAddClick,
  readOnly = false,
  readOnlyReason = null,
}: VectorDBEmptyStateProps): React.JSX.Element {
  const intl = useIntl();

  return (
    <div className={styles.emptyStateWrapper}>
      <NoDataEmptyState
        title={intl.formatMessage(messages.featureMappingTitle)}
        subtitle={intl.formatMessage(messages.featureMappingDesc)}
        size="sm"
        action={
          readOnly
            ? undefined
            : {
                kind: 'tertiary',
                text: intl.formatMessage(messages.addFeatureMappings),
                onClick: onAddClick,
              }
        }
      />
      {readOnly && (
        <PermissionTooltip reason={readOnlyReason}>
          <Button kind="tertiary" size="sm" disabled>
            {intl.formatMessage(messages.addFeatureMappings)}
          </Button>
        </PermissionTooltip>
      )}
    </div>
  );
}

export function VectorDBPanelBody({
  controller,
}: VectorDBPanelBodyProps): React.JSX.Element {
  const intl = useIntl();
  const { readOnly, readOnlyReason } = usePropertiesPanelReadOnly(controller);
  const [isTearsheetOpen, setIsTearsheetOpen] = useState(false);
  // Tracks whether the Advanced JSON textarea has been touched — gates the invalid
  // indicator so the textarea does not show red before the user types anything.
  const [advancedConfigDirty, setAdvancedConfigDirty] = useState(false);
  const [providerConfigError, setProviderConfigError] = useState<string | null>(null);
  // Holds the raw textarea value while the user is mid-edit and the JSON is not yet
  // valid. We never write an unparseable string to provider_config — that would corrupt
  // parsedSavedConfig and wipe managed keys (username, password, etc.) on the next render.
  const [advancedConfigDraft, setAdvancedConfigDraft] = useState<string | null>(null);
  // Tracks the user's chosen auth method. Seeded from saved config; updated when the
  // dropdown changes. Keeps the selector showing the chosen method even while the
  // relevant fields are still empty (before the user types a value).
  const [opensearchAuthMethod, setOpensearchAuthMethod] = useState<'none' | 'basic' | 'jwt' | 'aws'>('none');
  // Weaviate field errors are shown once the field is edited or an open attempt is blocked.
  const [weaviateTouched, setWeaviateTouched] = useState<ReadonlySet<string>>(new Set());
  const [weaviateOpenAttempted, setWeaviateOpenAttempted] = useState(false);
  // A new object per blocked attempt re-triggers focus even when the same field stays first.
  const [weaviateFocusRequest, setWeaviateFocusRequest] = useState<{ id: string } | null>(null);
  const [connectionOpen, setConnectionOpen] = useState(true);
  const [authenticationOpen, setAuthenticationOpen] = useState(true);

  // ── Operator metadata from Redux ──
  const operatorMetadata = useAppSelector(selectOperatorMetadata);
  const nodeAttributes = operatorMetadata[NodeOperator.VECTORDB]?.attributes ?? {};

  // ── Node data from Elyra appData ──
  const appData = (controller?.getAppData() ?? {}) as ElyraAppData;
  const currentNodeId: string = appData.nodeId ?? '';
  const pipelineFlow: object = appData.pipelineFlow ?? {};
  const rawNodeInputFeatures = appData.nodeFeatureMap?.[currentNodeId]?.input_features;
  // VectorDB introduces no output features of its own — mandatory_for_vector_db lives
  // on the features flowing into this node (input_features), not output_features.
  // Memoized so the fallback `{}` reference is stable across renders.
  const currentNodeInputFeatures = useMemo(
    () => rawNodeInputFeatures ?? {},
    [rawNodeInputFeatures]
  );
  // True while the background enrich API call is in-flight (Phase 1 of panel open).
  // Used to show a skeleton in the summary table instead of checkboxes with wrong state.
  const featuresLoading: boolean = appData.featuresLoading === true;

  // ── Extract providers dynamically from metadata ──
  const providerConfigAttr = nodeAttributes[ATTR.PROVIDER_CONFIG] as Record<string, unknown> | undefined;
  const providersMap = (providerConfigAttr?.providers ?? {}) as Record<string, unknown>;
  const providerOptions: string[] =
    Object.keys(providersMap).length > 0
      ? Object.keys(providersMap)
      : [VECTORDB_PROVIDERS.OPENSEARCH, VECTORDB_PROVIDERS.MILVUS];

  // ── Read saved provider + provider-specific config ──
  const defaultProvider =
    (nodeAttributes[ATTR.PROVIDER]?.default as string | undefined) ?? VECTORDB_PROVIDERS.OPENSEARCH;
  const provider =
    (controller?.getPropertyValue({ name: ATTR.PROVIDER }) as string | undefined) ?? defaultProvider;

  // All provider-specific differences (keys, labels, defaults) live here.
  const cfg = getProviderConfig(provider);

  // Extract similarity, engine and index type options from operator metadata for the active provider.
  const activeProvider = providersMap[provider] as Record<string, unknown> | undefined;
  const activeProviderProps = (
    (activeProvider?.['properties'] ?? {})
  ) as Record<string, { valid_values?: string[]; default?: string }>;
  // Index applicability rules (families, Lite subset, engine to algorithm map); absent on older backends.
  const applicability = activeProvider?.['applicability'] as VectorDBApplicability | undefined;
  const indexTypeValidValues: string[] | undefined = activeProviderProps[cfg.indexTypeKey]?.valid_values;
  const indexTypeDefault: string | undefined = activeProviderProps[cfg.indexTypeKey]?.default;

  const vectorSimilarityOptions: string[] =
    activeProviderProps[cfg.similarityKey]?.valid_values ?? cfg.defaultSimilarityValues;
  const vectorSimilarityDefault: string =
    activeProviderProps[cfg.similarityKey]?.default ?? cfg.defaultSimilarityValues[0] ?? '';

  const engineOptions: string[] =
    cfg.hasEngine ? (activeProviderProps[cfg.engineKey]?.valid_values ?? DEFAULT_ENGINE_VALUES) : [];
  const engineDefault: string =
    cfg.hasEngine ? (activeProviderProps[cfg.engineKey]?.default ?? 'faiss') : '';

  const rawProviderConfig = controller?.getPropertyValue({ name: ATTR.PROVIDER_CONFIG });
  const providerConfig =
    typeof rawProviderConfig === 'string'
      ? rawProviderConfig
      : typeof rawProviderConfig === 'object' && rawProviderConfig !== null
      ? JSON.stringify(rawProviderConfig, null, 2)
      : '';

  // Memoised so the same object reference is reused across renders when providerConfig
  // has not changed — avoids passing a new object to the tearsheet on every render.
  const parsedSavedConfig = useMemo<Record<string, unknown>>(() => {
    try { return JSON.parse(providerConfig) as Record<string, unknown>; }
    catch { return {}; }
  }, [providerConfig]);

  const savedVectorSimilarity =
    (parsedSavedConfig[cfg.similarityKey] as string | undefined) ?? vectorSimilarityDefault;
  const savedEngine =
    cfg.hasEngine ? ((parsedSavedConfig[cfg.engineKey] as string | undefined) ?? engineDefault) : '';

  // Resource name is stored inside provider_config under the provider-specific key.
  const savedResourceName =
    (parsedSavedConfig[cfg.resourceNameKey] as string | undefined) ?? '';

  // Read on every render — controller internal state changes but its reference
  // stays the same, so useMemo([controller]) never invalidates.
  const featureMappings =
    (controller?.getPropertyValue({ name: ATTR.FEATURE_MAPPINGS }) as FeatureMappingRow[] | undefined) ?? [];

  // add_sparse_vector is a top-level node parameter (not inside provider_config).
  // Default is false to match the backend default.
  const savedAddSparseVector =
    (controller?.getPropertyValue({ name: ATTR.ADD_SPARSE_VECTOR }) as boolean | undefined) ?? false;

  // ── Authentication & Connection Fields Helper ──
  // Write a single key into provider_config. Pass `extra` to stamp additional keys
  // atomically in the same write (e.g. auth_type alongside a Milvus credential field).
  // Clearing a key: pass '' | null | undefined as value.
  const updateProviderConfigField = (
    key: string,
    value: unknown,
    extra?: Record<string, unknown>
  ): void => {
    if (readOnly) { return; }
    const nextConfig = { ...parsedSavedConfig, ...extra };
    if (value === '' || value === null || value === undefined) {
      delete nextConfig[key];
    } else {
      nextConfig[key] = value;
    }
    controller?.updatePropertyValue({ name: ATTR.PROVIDER_CONFIG }, nextConfig);
  };

  // Stamp auth_type alongside any Milvus field written from the panel (connection or
  // credential) so the backend always knows which auth mode is active, even if the
  // dropdown was never touched. An explicitly saved auth_type is preserved as-is.
  const updateMilvusConfigField = (key: string, value: unknown): void => {
    updateProviderConfigField(key, value, { auth_type: milvusAuthType });
  };

  // Connection & Settings fields for OpenSearch
  const opensearchHost = (parsedSavedConfig.host as string | undefined) ?? 'localhost';
  const opensearchPort = parsedSavedConfig.port !== undefined && parsedSavedConfig.port !== null ? String(parsedSavedConfig.port) : '9200';
  // Input display values: saved value only (no default fallback). The defaults above feed
  // resolvedProviderConfig; showing them in the input would make a cleared field snap back
  // because clearing deletes the key. The placeholder shows the default instead.
  const opensearchHostDisplay = String(parsedSavedConfig.host ?? '');
  const opensearchPortDisplay = String(parsedSavedConfig.port ?? '');
  const opensearchUseSsl = (parsedSavedConfig.use_ssl as boolean | undefined) ?? false;
  const opensearchVerifyCerts = (parsedSavedConfig.verify_certs as boolean | undefined) ?? false;

  // Auth fields for OpenSearch
  const opensearchUsername = (parsedSavedConfig.username as string | undefined) ?? '';
  const opensearchPassword = (parsedSavedConfig.password as string | undefined) ?? '';
  const opensearchJwtToken = (parsedSavedConfig.jwt_token as string | undefined) ?? '';
  const opensearchAwsAuth = (parsedSavedConfig.aws_auth as boolean | undefined) ?? false;
  const opensearchAwsRegion = (parsedSavedConfig.aws_region as string | undefined) ?? '';

  // Derive the active auth method from saved config so the selector stays in sync
  // when the panel re-mounts or when provider_config is loaded from a saved flow.
  const derivedOpensearchAuthMethod: 'none' | 'basic' | 'jwt' | 'aws' =
    opensearchAwsAuth ? 'aws'
    : opensearchJwtToken ? 'jwt'
    : (opensearchUsername || opensearchPassword) ? 'basic'
    : 'none';

  // Connection & Settings fields for Milvus
  const milvusHost = (parsedSavedConfig.host as string | undefined) ?? 'localhost';
  const milvusPort = parsedSavedConfig.port !== undefined && parsedSavedConfig.port !== null ? String(parsedSavedConfig.port) : '19530';
  const milvusDatabase = (parsedSavedConfig.database as string | undefined) ?? 'default';
  const milvusHostDisplay = String(parsedSavedConfig.host ?? '');
  const milvusPortDisplay = String(parsedSavedConfig.port ?? '');
  const milvusDatabaseDisplay = String(parsedSavedConfig.database ?? '');
  const milvusSecure = (parsedSavedConfig.secure as boolean | undefined) ?? false;

  // Auth fields for Milvus
  const milvusAuthType = (parsedSavedConfig.auth_type as string | undefined) ?? 'standalone';
  const milvusUsername = (parsedSavedConfig.username as string | undefined) ?? '';
  const milvusPassword = (parsedSavedConfig.password as string | undefined) ?? '';
  const milvusToken = (parsedSavedConfig.token as string | undefined) ?? '';
  const milvusUri = (parsedSavedConfig.uri as string | undefined) ?? '';

  // Keys managed by the structured UI fields (connection, auth, settings accordions)
  // and by the feature mapping tearsheet (resource name, similarity, engine, index type).
  // These are excluded from the advanced JSON textarea. The provider's advancedOnlyKeys have
  // no dedicated control and stay editable there.
  const managedKeys = useMemo(
    () =>
      new Set([
        ...cfg.connectionKeys,
        ...cfg.resourceSpecificKeys.filter((k) => !cfg.advancedOnlyKeys.includes(k)),
      ]),
    [cfg]
  );

  // Advanced config: only the keys NOT covered by a structured input field.
  const advancedConfig = useMemo(() => {
    const filtered = Object.fromEntries(
      Object.entries(parsedSavedConfig).filter(([k]) => !managedKeys.has(k))
    );
    return Object.keys(filtered).length > 0 ? JSON.stringify(filtered, null, 2) : '';
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [providerConfig, provider]);

  // Merge display-side defaults into parsedSavedConfig for the enrichment API.
  // Untouched fields (host, port, use_ssl, etc.) are absent from parsedSavedConfig
  // but the backend still needs them — explicit saves always win.
  const resolvedProviderConfig = useMemo<Record<string, unknown>>(() => {
    if (provider === VECTORDB_PROVIDERS.OPENSEARCH) {
      const defaults: Record<string, unknown> = {
        host: opensearchHost,
        port: Number(opensearchPort),
        use_ssl: opensearchUseSsl,
      };
      if (opensearchUseSsl) {
        defaults.verify_certs = opensearchVerifyCerts;
      }
      // parsedSavedConfig spreads last so explicit saves always override defaults.
      return { ...defaults, ...parsedSavedConfig };
    }
    if (provider === VECTORDB_PROVIDERS.MILVUS) {
      const defaults: Record<string, unknown> = {
        auth_type: milvusAuthType,
        database: milvusDatabase,
        secure: milvusSecure,
      };
      if (milvusAuthType !== 'uri' && milvusAuthType !== 'lite') {
        defaults.host = milvusHost;
        defaults.port = Number(milvusPort);
      }
      return { ...defaults, ...parsedSavedConfig };
    }
    if (provider === VECTORDB_PROVIDERS.WEAVIATE) {
      return buildEnrichmentConfig(parsedSavedConfig);
    }
    return parsedSavedConfig;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider, parsedSavedConfig]);

  // ── Upstream feature inspection for Milvus Lite restriction ───────────────
  const hasUpstreamBinaryVector = useMemo(
    () =>
      Object.values(currentNodeInputFeatures).some(
        (feature) => feature?.type === 'vector_binary'
      ),
    [currentNodeInputFeatures]
  );

  const showMilvusLiteBinaryWarning =
    provider === VECTORDB_PROVIDERS.MILVUS &&
    milvusAuthType === 'lite' &&
    hasUpstreamBinaryVector;

  const showOpenSearchBinaryWarning =
    provider === VECTORDB_PROVIDERS.OPENSEARCH &&
    hasUpstreamBinaryVector;

  // ── Weaviate validation ───────────────────────────────────────────────────
  const weaviateErrors = useMemo(
    () => (provider === VECTORDB_PROVIDERS.WEAVIATE ? validateWeaviateConfig(parsedSavedConfig) : {}),
    [provider, parsedSavedConfig]
  );
  const shownWeaviateErrors = visibleErrors(weaviateErrors, weaviateTouched, weaviateOpenAttempted);
  // Announce the error in Authentication if the user cannot see the Connection controls.
  const weaviateTlsAlert = hasTlsError(shownWeaviateErrors) ? (
    <div id={WEAVIATE_TLS_ALERT_ID} className={common.formField}>
      <InlineNotification
        kind="error"
        role="alert"
        title={intl.formatMessage(messages.weaviateTlsAlertTitle)}
        subtitle={intl.formatMessage(messages.weaviateTlsAlert)}
        lowContrast
        hideCloseButton
      />
    </div>
  ) : null;

  // Focus moves one frame after render so the error text is attached and a re-opened section is focusable.
  useEffect(() => {
    if (!weaviateFocusRequest) { return undefined; }
    const frame = requestAnimationFrame(() => {
      const field = document.getElementById(weaviateFocusRequest.id);
      // Some controls carry the id on a wrapper; focus the control inside it.
      const target = field?.matches(FOCUSABLE_SELECTOR) ? field : field?.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      target?.focus();
    });
    return () => { cancelAnimationFrame(frame); };
  }, [weaviateFocusRequest]);

  // Weaviate controls report a complete next provider_config, so type switches are atomic writes.
  const handleWeaviateConfigChange = (next: Record<string, unknown>): void => {
    if (readOnly) { return; }
    setWeaviateTouched((previous) => new Set([...previous, ...changedKeys(parsedSavedConfig, next)]));
    controller?.updatePropertyValue({ name: ATTR.PROVIDER_CONFIG }, next);
  };

  // ── Required param validation ─────────────────────────────────────────────
  const validate = getRequiredParamValidator(nodeAttributes);
  const providerValidation = validate(ATTR.PROVIDER, provider);

  // Advanced textarea is invalid when:
  // - the user has a mid-edit draft that is not yet valid JSON (advancedConfigDraft !== null), OR
  // - the persisted value is not valid JSON (legacy data edge case).
  // Structured fields (Connection / Auth accordions) have their own independent validity — they
  // are always valid as long as they are well-typed inputs and never share this flag.
  const isAdvancedConfigValid = !advancedConfigDirty || (advancedConfigDraft === null && (advancedConfig === '' || isValidJsonObject(advancedConfig)));

  const handleAdvancedConfigChange = (e: React.ChangeEvent<HTMLTextAreaElement>): void => {
    if (readOnly) { return; }
    setAdvancedConfigDirty(true);
    setProviderConfigError(null);
    const raw = e.target.value;
    const trimmed = raw.trim();

    if (trimmed === '') {
      // User cleared the textarea — drop all non-managed keys, keep managed ones.
      setAdvancedConfigDraft(null);
      const managedOnly = Object.fromEntries(
        Object.entries(parsedSavedConfig).filter(([k]) => managedKeys.has(k))
      );
      controller?.updatePropertyValue({ name: ATTR.PROVIDER_CONFIG }, managedOnly);
      return;
    }

    try {
      const parsed = JSON.parse(trimmed) as Record<string, unknown>;
      // Valid JSON — persist immediately. Managed keys (username, password, etc.)
      // always win so the structured fields are never overwritten by the textarea.
      setAdvancedConfigDraft(null);
      const merged = {
        ...parsed,
        ...Object.fromEntries(Object.entries(parsedSavedConfig).filter(([k]) => managedKeys.has(k))),
      };
      controller?.updatePropertyValue({ name: ATTR.PROVIDER_CONFIG }, merged);
    } catch {
      // Invalid JSON mid-edit — keep raw text in local draft state only.
      // Never write an unparseable string to provider_config: doing so would corrupt
      // parsedSavedConfig on the next render and wipe managed keys like username/password.
      setAdvancedConfigDraft(raw);
    }
  };

  // ── Open tearsheet: validate config then open immediately ──
  // The tearsheet itself owns the API call and loading state.
  const handleOpenTearsheet = (): void => {
    const invalidWeaviateField = firstInvalidField(weaviateErrors);
    if (invalidWeaviateField) {
      setWeaviateOpenAttempted(true);
      if (isAuthenticationField(invalidWeaviateField)) {
        setAuthenticationOpen(true);
      } else {
        setConnectionOpen(true);
      }
      setWeaviateFocusRequest({ id: WEAVIATE_FIELD_IDS[invalidWeaviateField] });
      return;
    }
    if (advancedConfigDraft !== null || (advancedConfig !== '' && !isAdvancedConfigValid)) {
      setProviderConfigError(intl.formatMessage(messages.advancedConfigInvalidError));
      return;
    }
    setProviderConfigError(null);
    setIsTearsheetOpen(true);
  };

  const handleSaveFeatureMappings = (data: {
    resourceName: string;
    similarityMetric: string;
    engine: string;
    indexType?: string;
    clearIndexParameters?: boolean;
    removeIndexType?: boolean;
    featureMappings: FeatureMappingRow[];
    addSparseVector: boolean;
  }): void => {
    if (readOnly) { return; }
    const configPatch: Record<string, unknown> = {
      [cfg.resourceNameKey]: data.resourceName,
      [cfg.similarityKey]: data.similarityMetric,
    };
    if (provider === VECTORDB_PROVIDERS.MILVUS) {
      // Persist the displayed auth_type (saved value or the 'standalone' default).
      configPatch.auth_type = milvusAuthType;
    }
    if (cfg.hasEngine) {
      configPatch[cfg.engineKey] = data.engine;
    }
    // Only a new resource sends an index type; an existing resource keeps its saved value.
    if (data.indexType) {
      configPatch[cfg.indexTypeKey] = data.indexType;
    }
    let mergedConfig = mergeProviderConfig(providerConfig, configPatch);
    if (data.clearIndexParameters) {
      const { index_parameters: _cleared, ...rest } = mergedConfig;
      mergedConfig = rest;
    }
    if (data.removeIndexType) {
      const { [cfg.indexTypeKey]: _removed, ...rest } = mergedConfig;
      mergedConfig = rest;
    }
    controller?.updatePropertyValue({ name: ATTR.PROVIDER_CONFIG }, mergedConfig);
    controller?.updatePropertyValue({ name: ATTR.FEATURE_MAPPINGS }, data.featureMappings);
    // Persist add_sparse_vector as a top-level node parameter (Milvus sparse vectors,
    // Weaviate BM25). Providers without sparse support save false so a provider switch
    // produces a clean state — the backend treats absent/false identically.
    controller?.updatePropertyValue({ name: ATTR.ADD_SPARSE_VECTOR }, data.addSparseVector);
  };

  const hasMappings = featureMappings.length > 0 && Boolean(savedResourceName);

  // is_mandatory is persisted from the tearsheet (new saves) so mandatory rows are
  // correctly disabled in the summary table without needing a live enrichment call.
  // For legacy rows saved before is_mandatory existed, fall back to
  // input_features[feature].mandatory_for_vector_db — VectorDB consumes features
  // from upstream nodes, so mandatory flags live on input_features, not output_features.
  const summaryRows = featureMappings.map(({ feature_name, mapped_column_name, is_mandatory }) => ({
    feature: feature_name,
    column: mapped_column_name,
    isMandatory: is_mandatory ?? currentNodeInputFeatures[feature_name]?.mandatory_for_vector_db ?? false,
  }));

  const handleSummaryRemoveSelected = (featureNames: string[]): void => {
    if (readOnly) { return; }
    const toRemove = new Set(featureNames);
    const updated = featureMappings.filter((m) => !toRemove.has(m.feature_name));
    controller?.updatePropertyValue({ name: ATTR.FEATURE_MAPPINGS }, updated);
    // hasMappings requires both featureMappings.length > 0 AND a saved resource name.
    // If the user batch-removes all rows, clear index_name from provider_config too
    // so the panel reverts to the empty state instead of showing a blank summary card.
    if (updated.length === 0) {
      controller?.updatePropertyValue(
        { name: ATTR.PROVIDER_CONFIG },
        clearProviderConfigResource(parsedSavedConfig, cfg.resourceNameKey)
      );
    }
  };

  return (
    <div className={common.commonPropertiesPanelBody}>
      {/* ── Provider Dropdown ── */}
      <div className={common.formField}>
        <div className={common.labelWithTooltip}>
          <RequiredParamTooltip
            paramId={ATTR.PROVIDER}
            nodeAttributes={nodeAttributes}
            definition={nodeAttributes[ATTR.PROVIDER]?.description ?? 'Vector database backend provider'}
          >
            {intl.formatMessage(messages.provider)}
          </RequiredParamTooltip>
        </div>
        {readOnly ? (
          <ReadOnlyFieldValue id="vectordb-provider-dropdown" value={provider} />
        ) : (
          <Dropdown
            id="vectordb-provider-dropdown"
            label={intl.formatMessage(messages.selectProvider)}
            titleText={intl.formatMessage(messages.provider)}
            hideLabel
            items={providerOptions}
            selectedItem={provider || null}
            onChange={({ selectedItem }: { selectedItem?: string | null }) => {
              if (readOnly) { return; }
              if (selectedItem) {
                controller?.updatePropertyValue({ name: ATTR.PROVIDER }, selectedItem);
                // Wipe provider_config entirely on provider switch — connection params,
                // auth fields, and resource keys are all provider-specific and invalid
                // for a different backend. Feature mappings are also stale.
                controller?.updatePropertyValue({ name: ATTR.PROVIDER_CONFIG }, {});
                controller?.updatePropertyValue({ name: ATTR.FEATURE_MAPPINGS }, []);
                setProviderConfigError(null);
                setAdvancedConfigDraft(null);
                setAdvancedConfigDirty(false);
                setWeaviateTouched(new Set());
                setWeaviateOpenAttempted(false);
              }
            }}
            invalid={providerValidation.isInvalid}
            invalidText={providerValidation.errorMessage}
          />
        )}
      </div>

      {/* ── Provider Configuration Accordion ── */}
      <div className={common.formField}>
        <Accordion className={styles.providerAccordion}>
          {/* Connection Settings Accordion Item */}
          <AccordionItem
            title={intl.formatMessage(messages.connectionTitle)}
            open={connectionOpen}
            onHeadingClick={({ isOpen }) => { setConnectionOpen(isOpen); }}
          >
            {provider === VECTORDB_PROVIDERS.OPENSEARCH && (
              <div className={common.accordionContent}>
                <div className={common.formField}>
                  {readOnly ? (
                    <>
                      <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.host)}</span></div>
                      <ReadOnlyFieldValue id="opensearch-host" value={opensearchHostDisplay || opensearchHost} />
                    </>
                  ) : (
                    <TextInput
                      id="opensearch-host"
                      labelText={intl.formatMessage(messages.host)}
                      value={opensearchHostDisplay}
                      onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                        updateProviderConfigField('host', e.target.value);
                      }}
                      placeholder="localhost"
                    />
                  )}
                </div>
                <div className={common.formField}>
                  {readOnly ? (
                    <>
                      <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.port)}</span></div>
                      <ReadOnlyFieldValue id="opensearch-port" value={opensearchPortDisplay || opensearchPort} />
                    </>
                  ) : (
                    <TextInput
                      id="opensearch-port"
                      labelText={intl.formatMessage(messages.port)}
                      value={opensearchPortDisplay}
                      onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                        const num = parseInt(e.target.value, 10);
                        updateProviderConfigField('port', Number.isNaN(num) ? e.target.value : num);
                      }}
                      placeholder="9200"
                    />
                  )}
                </div>
                <div className={common.formField}>
                  {readOnly ? (
                    <>
                      <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.useSsl)}</span></div>
                      <ReadOnlyFieldValue
                        id="opensearch-use-ssl"
                        value={opensearchUseSsl ? intl.formatMessage(messages.on) : intl.formatMessage(messages.off)}
                      />
                    </>
                  ) : (
                    <Toggle
                      id="opensearch-use-ssl"
                      labelText={intl.formatMessage(messages.useSsl)}
                      labelA={intl.formatMessage(messages.off)}
                      labelB={intl.formatMessage(messages.on)}
                      toggled={opensearchUseSsl}
                      onToggle={(checked: boolean) => {
                        updateProviderConfigField('use_ssl', checked);
                      }}
                    />
                  )}
                </div>
                {opensearchUseSsl && (
                  <div className={common.formField}>
                    {readOnly ? (
                      <>
                        <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.verifySslCerts)}</span></div>
                        <ReadOnlyFieldValue
                          id="opensearch-verify-certs"
                          value={opensearchVerifyCerts ? intl.formatMessage(messages.on) : intl.formatMessage(messages.off)}
                        />
                      </>
                    ) : (
                      <Toggle
                        id="opensearch-verify-certs"
                        labelText={intl.formatMessage(messages.verifySslCerts)}
                        labelA={intl.formatMessage(messages.off)}
                        labelB={intl.formatMessage(messages.on)}
                        toggled={opensearchVerifyCerts}
                        onToggle={(checked: boolean) => {
                          updateProviderConfigField('verify_certs', checked);
                        }}
                      />
                    )}
                  </div>
                )}
              </div>
            )}

            {provider === VECTORDB_PROVIDERS.MILVUS && (
              <div className={common.accordionContent}>
                {milvusAuthType !== 'uri' && milvusAuthType !== 'lite' && (
                  <>
                    <div className={common.formField}>
                      {readOnly ? (
                        <>
                          <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.host)}</span></div>
                          <ReadOnlyFieldValue id="milvus-host" value={milvusHostDisplay || milvusHost} />
                        </>
                      ) : (
                        <TextInput
                          id="milvus-host"
                          labelText={intl.formatMessage(messages.host)}
                          value={milvusHostDisplay}
                          onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                            updateMilvusConfigField('host', e.target.value);
                          }}
                          placeholder="localhost"
                        />
                      )}
                    </div>
                    <div className={common.formField}>
                      {readOnly ? (
                        <>
                          <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.port)}</span></div>
                          <ReadOnlyFieldValue id="milvus-port" value={milvusPortDisplay || milvusPort} />
                        </>
                      ) : (
                        <TextInput
                          id="milvus-port"
                          labelText={intl.formatMessage(messages.port)}
                          value={milvusPortDisplay}
                          onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                            const num = parseInt(e.target.value, 10);
                            updateMilvusConfigField('port', Number.isNaN(num) ? e.target.value : num);
                          }}
                          placeholder="19530"
                        />
                      )}
                    </div>
                  </>
                )}
                <div className={common.formField}>
                  {readOnly ? (
                    <>
                      <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.databaseName)}</span></div>
                      <ReadOnlyFieldValue id="milvus-database" value={milvusDatabaseDisplay || milvusDatabase} />
                    </>
                  ) : (
                    <TextInput
                      id="milvus-database"
                      labelText={intl.formatMessage(messages.databaseName)}
                      value={milvusDatabaseDisplay}
                      onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                        updateMilvusConfigField('database', e.target.value);
                      }}
                      placeholder="default"
                    />
                  )}
                </div>
                {milvusAuthType !== 'uri' && milvusAuthType !== 'lite' && (
                  <div className={common.formField}>
                    {readOnly ? (
                      <>
                        <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.secureTls)}</span></div>
                        <ReadOnlyFieldValue
                          id="milvus-secure"
                          value={milvusSecure ? intl.formatMessage(messages.on) : intl.formatMessage(messages.off)}
                        />
                      </>
                    ) : (
                      <Toggle
                        id="milvus-secure"
                        labelText={intl.formatMessage(messages.secureTls)}
                        labelA={intl.formatMessage(messages.off)}
                        labelB={intl.formatMessage(messages.on)}
                        toggled={milvusSecure}
                        onToggle={(checked: boolean) => {
                          updateMilvusConfigField('secure', checked);
                        }}
                      />
                    )}
                  </div>
                )}
              </div>
            )}

            {provider === VECTORDB_PROVIDERS.WEAVIATE && (
              <WeaviateConnectionFields
                config={parsedSavedConfig}
                errors={shownWeaviateErrors}
                onChange={handleWeaviateConfigChange}
                readOnly={readOnly}
              />
            )}
            {connectionOpen && weaviateTlsAlert}
          </AccordionItem>

          {/* Authentication Accordion Item */}
          <AccordionItem
            title={intl.formatMessage(messages.authenticationTitle)}
            open={authenticationOpen}
            onHeadingClick={({ isOpen }) => { setAuthenticationOpen(isOpen); }}
          >
            {provider === VECTORDB_PROVIDERS.OPENSEARCH && (
              <div className={common.accordionContent}>
                {/* Auth method selector — maps to the three mutually exclusive backend auth paths */}
                <div className={common.formField}>
                  {readOnly ? (
                    <>
                      <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.authMethod)}</span></div>
                      <ReadOnlyFieldValue
                        id="opensearch-auth-method"
                        value={(() => {
                          const method = derivedOpensearchAuthMethod !== 'none' ? derivedOpensearchAuthMethod : opensearchAuthMethod;
                          if (method === 'basic') { return intl.formatMessage(messages.authBasic); }
                          if (method === 'jwt') { return intl.formatMessage(messages.authJwt); }
                          if (method === 'aws') { return intl.formatMessage(messages.authAws); }
                          return intl.formatMessage(messages.authNone);
                        })()}
                      />
                    </>
                  ) : (
                    <Dropdown
                      id="opensearch-auth-method"
                      titleText={intl.formatMessage(messages.authMethod)}
                      label={intl.formatMessage(messages.selectMethod)}
                      items={['none', 'basic', 'jwt', 'aws']}
                      itemToString={(item: string | null) => {
                        if (item === 'none') { return intl.formatMessage(messages.authNone); }
                        if (item === 'basic') { return intl.formatMessage(messages.authBasic); }
                        if (item === 'jwt') { return intl.formatMessage(messages.authJwt); }
                        if (item === 'aws') { return intl.formatMessage(messages.authAws); }
                        return item ?? '';
                      }}
                      selectedItem={derivedOpensearchAuthMethod !== 'none' ? derivedOpensearchAuthMethod : opensearchAuthMethod}
                      onChange={({ selectedItem }: { selectedItem?: string | null }) => {
                        if (readOnly) { return; }
                        const next = (selectedItem ?? 'none') as 'none' | 'basic' | 'jwt' | 'aws';
                        setOpensearchAuthMethod(next);
                        // Clear all auth fields from the previous method so the backend
                        // never sees more than one auth method at a time.
                        const cleared: Record<string, unknown> = { ...parsedSavedConfig };
                        delete cleared.username;
                        delete cleared.password;
                        delete cleared.jwt_token;
                        delete cleared.aws_auth;
                        delete cleared.aws_region;
                        controller?.updatePropertyValue({ name: ATTR.PROVIDER_CONFIG }, cleared);
                      }}
                    />
                  )}
                </div>

                {/* Basic auth fields */}
                {(derivedOpensearchAuthMethod === 'basic' || (derivedOpensearchAuthMethod === 'none' && opensearchAuthMethod === 'basic')) && (
                  <>
                    <div className={common.formField}>
                      {readOnly ? (
                        <>
                          <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.username)}</span></div>
                          <ReadOnlyFieldValue id="opensearch-username" value={opensearchUsername} />
                        </>
                      ) : (
                        <TextInput
                          id="opensearch-username"
                          labelText={intl.formatMessage(messages.username)}
                          value={opensearchUsername}
                          onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                            updateProviderConfigField('username', e.target.value);
                          }}
                          placeholder="admin"
                        />
                      )}
                    </div>
                    <div className={common.formField}>
                      <VaultInput
                        id="opensearch-password"
                        labelText={intl.formatMessage(messages.password)}
                        value={opensearchPassword}
                        readOnly={readOnly}
                        onChange={(v: string) => {
                          updateProviderConfigField('password', v);
                        }}
                      />
                    </div>
                  </>
                )}

                {/* JWT token field */}
                {(derivedOpensearchAuthMethod === 'jwt' || (derivedOpensearchAuthMethod === 'none' && opensearchAuthMethod === 'jwt')) && (
                  <div className={common.formField}>
                    <VaultInput
                      id="opensearch-jwt-token"
                      labelText={intl.formatMessage(messages.jwtToken)}
                      value={opensearchJwtToken}
                      readOnly={readOnly}
                      onChange={(v: string) => {
                        updateProviderConfigField('jwt_token', v);
                      }}
                    />
                  </div>
                )}

                {/* AWS IAM fields */}
                {(derivedOpensearchAuthMethod === 'aws' || (derivedOpensearchAuthMethod === 'none' && opensearchAuthMethod === 'aws')) && (
                  <div className={common.formField}>
                    {readOnly ? (
                      <>
                        <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.awsRegion)}</span></div>
                        <ReadOnlyFieldValue id="opensearch-aws-region" value={opensearchAwsRegion} />
                      </>
                    ) : (
                      <TextInput
                        id="opensearch-aws-region"
                        labelText={intl.formatMessage(messages.awsRegion)}
                        value={opensearchAwsRegion}
                        onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                          updateProviderConfigField('aws_region', e.target.value);
                          // aws_auth flag must be true when AWS IAM is the chosen method
                          updateProviderConfigField('aws_auth', true);
                        }}
                        placeholder="us-east-1"
                      />
                    )}
                  </div>
                )}
              </div>
            )}

            {provider === VECTORDB_PROVIDERS.MILVUS && (
              <div className={common.accordionContent}>
                <div className={common.formField}>
                  {readOnly ? (
                    <>
                      <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.authType)}</span></div>
                      <ReadOnlyFieldValue id="milvus-auth-type" value={milvusAuthType} />
                    </>
                  ) : (
                    <Dropdown
                      id="milvus-auth-type"
                      label={intl.formatMessage(messages.selectAuthType)}
                      titleText={intl.formatMessage(messages.authType)}
                      items={['standalone', 'grpc', 'uri', 'token', 'lite']}
                      selectedItem={milvusAuthType}
                      onChange={({ selectedItem }: { selectedItem?: string | null }) => {
                        if (readOnly) { return; }
                        if (selectedItem) {
                          // Clear all auth-type-specific fields from the previous selection
                          // and write the new auth_type atomically so the backend never sees
                          // a mix of fields from different auth types.
                          const cleared: Record<string, unknown> = { ...parsedSavedConfig };
                          delete cleared.username;
                          delete cleared.password;
                          delete cleared.token;
                          delete cleared.uri;
                          cleared.auth_type = selectedItem;
                          controller?.updatePropertyValue({ name: ATTR.PROVIDER_CONFIG }, cleared);
                        }
                      }}
                    />
                  )}
                </div>
                {(milvusAuthType === 'standalone' || milvusAuthType === 'grpc' || milvusAuthType === 'token') && (
                  <div className={common.formField}>
                    {readOnly ? (
                      <>
                        <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.username)}</span></div>
                        <ReadOnlyFieldValue id="milvus-username" value={milvusUsername} />
                      </>
                    ) : (
                      <TextInput
                        id="milvus-username"
                        labelText={intl.formatMessage(messages.username)}
                        value={milvusUsername}
                        onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                          updateMilvusConfigField('username', e.target.value);
                        }}
                      />
                    )}
                  </div>
                )}
                {(milvusAuthType === 'standalone' || milvusAuthType === 'grpc') && (
                  <div className={common.formField}>
                    <VaultInput
                      id="milvus-password"
                      labelText={intl.formatMessage(messages.password)}
                      labelComponent={
                        <div className={common.labelWithTooltip}>
                          <DefinitionTooltip
                            definition={intl.formatMessage(messages.passwordTooltip)}
                            openOnHover
                            align="right"
                          >
                            {intl.formatMessage(messages.password)}
                          </DefinitionTooltip>
                        </div>
                      }
                      value={milvusPassword}
                      readOnly={readOnly}
                      onChange={(v: string) => {
                        updateMilvusConfigField('password', v);
                      }}
                    />
                  </div>
                )}
                {milvusAuthType === 'token' && (
                  <div className={common.formField}>
                    <VaultInput
                      id="milvus-token"
                      labelText={intl.formatMessage(messages.token)}
                      labelComponent={
                        <div className={common.labelWithTooltip}>
                          <DefinitionTooltip
                            definition={intl.formatMessage(messages.tokenTooltip)}
                            openOnHover
                            align="right"
                          >
                            {intl.formatMessage(messages.token)}
                          </DefinitionTooltip>
                        </div>
                      }
                      value={milvusToken}
                      readOnly={readOnly}
                      onChange={(v: string) => {
                        updateMilvusConfigField('token', v);
                      }}
                    />
                  </div>
                )}
                {(milvusAuthType === 'uri' || milvusAuthType === 'lite') && (
                  <div className={common.formField}>
                    {readOnly ? (
                      <>
                        <div className={common.labelWithTooltip}><span>{intl.formatMessage(messages.uri)}</span></div>
                        <ReadOnlyFieldValue id="milvus-uri" value={milvusUri} />
                      </>
                    ) : (
                      <TextInput
                        id="milvus-uri"
                        labelText={intl.formatMessage(messages.uri)}
                        value={milvusUri}
                        onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                          updateMilvusConfigField('uri', e.target.value);
                        }}
                        placeholder={milvusAuthType === 'lite' ? './milvus_demo.db' : 'https://xxx.zillizcloud.com'}
                      />
                    )}
                  </div>
                )}
              </div>
            )}

            {provider === VECTORDB_PROVIDERS.WEAVIATE && (
              <WeaviateAuthFields
                config={parsedSavedConfig}
                errors={shownWeaviateErrors}
                onChange={handleWeaviateConfigChange}
                readOnly={readOnly}
              />
            )}
            {!connectionOpen && weaviateTlsAlert}
          </AccordionItem>

          {/* Advanced JSON Accordion Item */}
          <AccordionItem title={intl.formatMessage(messages.advancedTitle)}>
            <div className={common.accordionContent}>
              <div className={common.formField}>
                {readOnly ? (
                  <>
                    <div className={common.labelWithTooltip}>
                      <span>{intl.formatMessage(messages.additionalConfig)}</span>
                    </div>
                    <ReadOnlyFieldValue
                      id="vectordb-provider-config-textarea"
                      value={advancedConfig}
                      code
                    />
                  </>
                ) : (
                  <TextArea
                    id="vectordb-provider-config-textarea"
                    labelText={intl.formatMessage(messages.additionalConfig)}
                    placeholder="{}"
                    helperText={intl.formatMessage(messages.additionalConfigHelperText)}
                    rows={5}
                    value={advancedConfigDraft ?? advancedConfig}
                    onChange={handleAdvancedConfigChange}
                    invalid={!isAdvancedConfigValid}
                    invalidText={intl.formatMessage(messages.additionalConfigInvalid)}
                  />
                )}
              </div>
            </div>
          </AccordionItem>
        </Accordion>
      </div>

      {/* ── Milvus Lite binary vector restriction warning ── */}
      {showMilvusLiteBinaryWarning && (
        <div className={common.formField}>
          <InlineNotification
            kind="warning"
            title={intl.formatMessage(messages.milvusLiteBinaryWarningTitle)}
            subtitle={intl.formatMessage(messages.milvusLiteBinaryWarning)}
            lowContrast
            hideCloseButton
          />
        </div>
      )}

      {/* ── OpenSearch binary vector restriction warning ── */}
      {showOpenSearchBinaryWarning && (
        <div className={common.formField}>
          <InlineNotification
            kind="warning"
            title={intl.formatMessage(messages.openSearchBinaryWarningTitle)}
            subtitle={intl.formatMessage(messages.openSearchBinaryWarning)}
            lowContrast
            hideCloseButton
          />
        </div>
      )}

      {/* ── Provider configuration validation error ── */}
      {providerConfigError && (
        <InlineNotification
          kind="error"
          title={intl.formatMessage(messages.errorTitle)}
          subtitle={providerConfigError}
          lowContrast
          hideCloseButton
        />
      )}

      {hasMappings && (
        /* ── Summary card: shown after save ── */
        <VectorDBSummaryTable
          savedResourceName={savedResourceName}
          rows={summaryRows}
          onRemove={handleSummaryRemoveSelected}
          onEdit={handleOpenTearsheet}
          loading={featuresLoading}
          readOnly={readOnly}
          readOnlyReason={readOnlyReason}
        />
      )}

      {!hasMappings && (
        /* ── Empty state: shown before first save ── */
        <VectorDBEmptyState
          onAddClick={handleOpenTearsheet}
          readOnly={readOnly}
          readOnlyReason={readOnlyReason}
        />
      )}

      {/* ── Feature Mapping Tearsheet ── */}
      {/* Always mounted so Carbon's close animation plays; state resets inside on open. */}
      <VectorDBFeatureMappingTearsheet
        open={isTearsheetOpen}
        onClose={() => { setIsTearsheetOpen(false); }}
        onSave={handleSaveFeatureMappings}
        providerCfg={cfg}
        provider={provider}
        savedResourceName={savedResourceName}
        currentFeatureMappings={featureMappings}
        pipelineFlow={pipelineFlow}
        nodeId={currentNodeId}
        parsedProviderConfig={resolvedProviderConfig}
        vectorSimilarityOptions={vectorSimilarityOptions}
        savedVectorSimilarity={savedVectorSimilarity}
        engineOptions={engineOptions}
        savedEngine={savedEngine}
        indexTypeValidValues={indexTypeValidValues}
        indexTypeDefault={indexTypeDefault}
        applicability={applicability}
        addSparseVector={savedAddSparseVector}
        readOnly={readOnly}
        readOnlyReason={readOnlyReason}
      />
    </div>
  );
}
