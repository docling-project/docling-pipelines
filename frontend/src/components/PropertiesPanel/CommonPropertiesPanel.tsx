/**
 * Common Properties Panel - custom panel rendered by Elyra's CommonProperties
 *
 * This component is used as a `customPanel` registered via CommonPropertiesPanelWrapper.
 * Elyra's CommonProperties (with rightFlyout: true) manages the flyout container,
 * expand/collapse button, and Save/Cancel buttons.
 * This panel only renders the inner content: header (icon, label, description) + tabs.
 *
 * To add a configuration panel for a new operator, create a component under
 * CustomPanels/<OperatorName>/ and add it to OPERATOR_PANEL_MAP below.
 */

import {
  useState,
  useRef,
  useEffect,
  useCallback,
  useMemo,
  type ChangeEvent,
  type ComponentType,
  type JSX,
} from 'react';
import {
  Tabs,
  TabList,
  Tab,
  TabPanels,
  TabPanel,
  TextInput,
  IconButton,
  InlineLoading,
  InlineNotification,
} from '@carbon/react';
import { Edit } from '@carbon/icons-react';
import { useIntl } from 'react-intl';
import { useAppSelector } from '@/hooks';
import {
  selectOperatorMetadata,
  selectOperatorsLoading,
  selectOperatorsError,
} from '@/selectors';
import { NodeOperator } from '@/constants/operators';
import { getOperatorLabel } from '@/constants/operatorLabels';
import { getIconForOperator } from '@/utils/paletteEnhancer';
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
import { InputFeaturesTab, OutputFeaturesTab } from './FeatureTabs';
import type { NodeFeatureMap } from '@/utils/fetchNodeFeatures';
import type { ElyraAppData, ElyraController, FeatureAttributes } from '@/types';
import styles from './CommonPropertiesPanel.module.scss';
import { PROPERTIES_PANEL_CONSTANTS } from '@/constants/propertiesPanelConstants';
import { shouldDisableSave } from './saveValidation';
import {
  messages,
  getErrorMessageForCode,
} from './CommonPropertiesPanel.messages';
import {
  ConfigurationPanelState,
  METADATA_INDEPENDENT_OPERATORS,
  getConfigurationPanelState,
} from './panelState';
import type { OperatorFeature } from '@/types';

// ---------------------------------------------------------------------------
// Operator → ConfigureComponent map
// Add new operator panels here as they are implemented.
// TODO: Register additional operator panels here once their metadata is confirmed.
// ---------------------------------------------------------------------------
const OPERATOR_PANEL_MAP: Record<string, ComponentType<{ controller: ElyraController }>> = {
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

interface CommonPropertiesPanelProps {
  // Elyra customPanel props
  parameters?: unknown;
  controller?: ElyraController;
  data?: unknown;
}

/**
 * Inner panel content rendered by Elyra CommonProperties as a customPanel.
 * Do NOT add Save/Cancel buttons or outer flyout wrappers here —
 * CommonProperties (rightFlyout: true) provides those automatically.
 */
export function CommonPropertiesPanel({
  controller,
}: CommonPropertiesPanelProps): JSX.Element {
  const intl = useIntl();
  const [selectedTab, setSelectedTab] = useState(0);

  // Resolve node info from Elyra controller app data
  const appData = (controller?.getAppData() ?? {}) as ElyraAppData;
  const currentNodeId: string = appData.nodeId ?? '';
  const nodes = appData.pipelineFlow?.pipelines?.[0]?.nodes ?? [];
  const selectedNode = nodes.find((n) => n.id === currentNodeId);
  const operatorName: string = selectedNode?.op ?? '';
  // Feature map and loading state passed in from Canvas.tsx via appData
  const nodeFeatureMap: NodeFeatureMap = appData.nodeFeatureMap ?? {};
  const featuresLoading: boolean = appData.featuresLoading === true;
  const isReadOnly: boolean = appData.readOnly === true;
  const currentNodeFeatures = nodeFeatureMap[currentNodeId] ?? { input_features: {}, output_features: {} };

  const metadata = getOperatorLabel(operatorName);

  // Display label — Source of truth from controller property value if set, else fallback to metadata label
  const computedLabel: string =
    (controller?.getPropertyValue({ name: PROPERTIES_PANEL_CONSTANTS.DISPLAY_LABEL_PROPERTY }) as string | undefined) ??
    selectedNode?.app_data?.ui_data?.label ??
    metadata.label;

  const [isEditingLabel, setIsEditingLabel] = useState(false);
  const displayLabelInputRef = useRef<HTMLInputElement>(null);

  const handleEditLabel = (): void => {
    setIsEditingLabel(true);
    setTimeout(() => {
      displayLabelInputRef.current?.focus();
    }, 0);
  };

  const handleLabelChange = (e: ChangeEvent<HTMLInputElement>): void => {
    const newValue = e.target.value;
    controller?.updatePropertyValue({ name: PROPERTIES_PANEL_CONSTANTS.DISPLAY_LABEL_PROPERTY }, newValue);
  };

  const handleLabelBlur = (): void => {
    setIsEditingLabel(false);
  };

  const operatorMetadata = useAppSelector(selectOperatorMetadata);
  const operatorsLoading = useAppSelector(selectOperatorsLoading);
  const operatorsError = useAppSelector(selectOperatorsError);

  const nodeAttributes = useMemo(
    (): Record<string, OperatorFeature> => operatorMetadata[operatorName]?.attributes ?? {},
    [operatorMetadata, operatorName]
  );

  const hasPopulatedAttributes = useMemo(
    (): boolean => Object.keys(nodeAttributes).length > 0,
    [nodeAttributes]
  );

  // Look up the operator-specific configuration panel (falls back to null = placeholder)
  const ConfigureComponent = OPERATOR_PANEL_MAP[operatorName] ?? null;
  const hasRegisteredPanel = Boolean(ConfigureComponent);
  const isMetadataIndependent = METADATA_INDEPENDENT_OPERATORS.has(operatorName);

  const panelState = useMemo(
    (): ConfigurationPanelState =>
      getConfigurationPanelState({
        hasRegisteredPanel,
        isMetadataIndependent,
        hasPopulatedAttributes,
        isLoading: operatorsLoading,
      }),
    [hasRegisteredPanel, isMetadataIndependent, hasPopulatedAttributes, operatorsLoading]
  );

  // Disable the Save button whenever readOnly, a required attribute is missing a value,
  // or an operator-specific value (e.g. chunker chunk_size) is out of range.
  const updateSaveButton = useCallback((): void => {
    const propertyValues = (controller?.getPropertyValues?.() ?? {}) as Record<string, unknown>;

    const shouldDisable = isReadOnly || shouldDisableSave(operatorName, nodeAttributes, propertyValues);

    controller?.setSaveButtonDisable(shouldDisable);
  }, [controller, nodeAttributes, isReadOnly, operatorName]);

  useEffect(() => {
    updateSaveButton();
  }, [updateSaveButton]);

  const inputFeatures = currentNodeFeatures.input_features;
  const ownOutputFeatures = currentNodeFeatures.output_features;

  // The Output tab should show everything a downstream node would receive:
  // the node's own new features PLUS the input features that pass through.
  // Merge nodes are excluded — the backend already writes their union directly
  // into output_features (the active strategy bucket).
  const isMerge = operatorName === 'merge';
  const outputFeatures: Record<string, FeatureAttributes> = isMerge
    ? ownOutputFeatures
    : { ...inputFeatures, ...ownOutputFeatures };

  return (
    <div className={styles.commonPropertiesPanelContainer}>
      {/* Header: operator icon + operator type label */}
      <div className={styles.commonPropertiesPanelHeader}>
        <span className={styles.nodeIcon}>{getIconForOperator(operatorName)}</span>
        <p className={styles.nodeLabel}>{metadata.label}</p>
      </div>

      {/* Editable display label */}
      <div className={styles.displayLabel}>
        <TextInput
          id="displayLabel"
          ref={displayLabelInputRef}
          value={computedLabel}
          size="sm"
          labelText={intl.formatMessage(messages.displayName)}
          hideLabel
          readOnly={!isEditingLabel}
          onChange={handleLabelChange}
          onBlur={handleLabelBlur}
        />
        {!isEditingLabel && !isReadOnly && (
          <IconButton
            label={intl.formatMessage(messages.editDisplayName)}
            autoAlign
            size="sm"
            kind="ghost"
            onClick={handleEditLabel}
          >
            <Edit />
          </IconButton>
        )}
      </div>

      {/* Node description */}
      <div className={styles.nodeDescription}>{metadata.description}</div>

      {/* Configuration / Input / Output tabs */}
      <Tabs
        selectedIndex={selectedTab}
        onChange={({ selectedIndex }): void => {
          setSelectedTab(selectedIndex);
        }}
      >
        <TabList aria-label={intl.formatMessage(messages.tabsAriaLabel)}>
          <Tab>{intl.formatMessage(messages.configurationTab)}</Tab>
          <Tab>{intl.formatMessage(messages.inputTab)}</Tab>
          <Tab>{intl.formatMessage(messages.outputTab)}</Tab>
        </TabList>
        <TabPanels>
          <TabPanel>
            <div className={styles.tabContent}>
              {panelState === ConfigurationPanelState.LOADING && (
                <InlineLoading
                  status="active"
                  description={intl.formatMessage(messages.loadingConfiguration)}
                  aria-live="polite"
                />
              )}
              {panelState === ConfigurationPanelState.ERROR && (
                <InlineNotification
                  kind="error"
                  lowContrast
                  hideCloseButton
                  title={intl.formatMessage(getErrorMessageForCode(operatorsError))}
                  role="alert"
                />
              )}
              {panelState === ConfigurationPanelState.PLACEHOLDER && (
                <p className={styles.configurationLabel}>
                  {intl.formatMessage(messages.configurationPlaceholder)}
                </p>
              )}
              {(panelState === ConfigurationPanelState.FORM ||
                panelState === ConfigurationPanelState.METADATA_INDEPENDENT) &&
                ConfigureComponent &&
                controller && (
                  <fieldset
                    disabled={isReadOnly}
                    style={{ border: 0, margin: 0, padding: 0, minWidth: 0 }}
                  >
                    <ConfigureComponent key={currentNodeId} controller={controller} />
                  </fieldset>
                )}
            </div>
          </TabPanel>
          <TabPanel>
            <InputFeaturesTab
              nodeId={currentNodeId}
              inputFeatures={inputFeatures}
              pipelineNodes={nodes}
              isLoading={featuresLoading}
            />
          </TabPanel>
          <TabPanel>
            <OutputFeaturesTab
              nodeId={currentNodeId}
              outputFeatures={outputFeatures}
              pipelineNodes={nodes}
              isLoading={featuresLoading}
              controller={controller}
            />
          </TabPanel>
        </TabPanels>
      </Tabs>
    </div>
  );
}
