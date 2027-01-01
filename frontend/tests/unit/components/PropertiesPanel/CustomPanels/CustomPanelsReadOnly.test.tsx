import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, fireEvent, act } from '@testing-library/react';
import { renderWithProviders } from '../../../../utils/renderWithProviders';
import type { ElyraController } from '@/types';
import { ACLPanelBody } from '@/components/PropertiesPanel/CustomPanels/ACL/ACL';
import { AnnotationFilterPanelBody } from '@/components/PropertiesPanel/CustomPanels/AnnotationFilter/AnnotationFilter';
import { ConditionBuilderTearsheet } from '@/components/PropertiesPanel/CustomPanels/AnnotationFilter/ConditionBuilderTearsheet';
import { DocQualityPanelBody } from '@/components/PropertiesPanel/CustomPanels/DocQuality/DocQuality';
import { DocumentClassifierPanelBody } from '@/components/PropertiesPanel/CustomPanels/DocumentClassifier/DocumentClassifier';
import { EdedupPanelBody } from '@/components/PropertiesPanel/CustomPanels/Ededup/Ededup';
import { EmbeddingsPanelBody } from '@/components/PropertiesPanel/CustomPanels/Embeddings/Embeddings';
import { ExtractPanelBody } from '@/components/PropertiesPanel/CustomPanels/Extract/Extract';
import { IngestSourcePanelBody } from '@/components/PropertiesPanel/CustomPanels/IngestSource/IngestSource';
import { KeywordCountPanelBody } from '@/components/PropertiesPanel/CustomPanels/KeywordCount/KeywordCount';
import { MergingPanelBody } from '@/components/PropertiesPanel/CustomPanels/Merging/Merging';
import { PiiAndHapPanelBody } from '@/components/PropertiesPanel/CustomPanels/PiiAndHap/PiiAndHap';
import { ReadabilityPanelBody } from '@/components/PropertiesPanel/CustomPanels/Readability/Readability';
import { StorageOutputPanelBody } from '@/components/PropertiesPanel/CustomPanels/StorageOutput/StorageOutput';
import { VectorDBPanelBody } from '@/components/PropertiesPanel/CustomPanels/VectorDB/VectorDB';
import { VectorDBFeatureMappingTearsheet } from '@/components/PropertiesPanel/CustomPanels/VectorDB/VectorDBFeatureMappingTearsheet';
import { getProviderConfig } from '@/components/PropertiesPanel/CustomPanels/VectorDB/constants';
import { getProviderModels } from '@/services/api';

vi.mock('@/services/api', () => ({
  getDocumentClasses: vi.fn().mockResolvedValue({
    data: [{ document_type: 'invoice' }, { document_type: 'contract' }],
  }),
  enrichFlowFeatures: vi.fn().mockResolvedValue({ data: { pipelines: [] } }),
  getProviderModels: vi.fn().mockResolvedValue({ models: [] }),
}));

vi.mock('@/components/PropertiesPanel/CustomPanels/VectorDB/vectordb-enrichment', () => ({
  enrichFlowFeaturesForNode: vi.fn().mockResolvedValue({
    available_resources: ['my_index'],
    feature_mappings: [
      { feature_name: 'content', mapped_column_name: 'text', is_mandatory: true },
      { feature_name: 'author', mapped_column_name: 'author_col', is_mandatory: false },
    ],
    available_features: {
      content: { name: 'content', type: 'string', description: 'Text', mandatory_for_vector_db: true },
      author: { name: 'author', type: 'string', description: 'Author', mandatory_for_vector_db: false },
    },
    stored_resource_metadata: { vector_similarity: 'cosine', dimension_size: 768 },
  }),
}));

const READ_ONLY_REASON = 'You need the editor role to do this';

function makeReadOnlyController(
  props: Record<string, unknown> = {},
  appDataOverrides: Record<string, unknown> = {}
): ElyraController & {
  updatePropertyValue: ReturnType<typeof vi.fn<ElyraController['updatePropertyValue']>>;
  setSaveButtonDisable: ReturnType<typeof vi.fn<NonNullable<ElyraController['setSaveButtonDisable']>>>;
} {
  return {
    getAppData: vi.fn(() => ({
      nodeId: 'node-1',
      readOnly: true,
      readOnlyReason: READ_ONLY_REASON,
      operatorMetadata: {},
      pipelineFlow: { pipelines: [{ nodes: [{ id: 'node-1', op: 'noop' }] }] },
      nodeFeatureMap: {},
      featuresLoading: false,
      ...appDataOverrides,
    })),
    getPropertyValue: vi.fn(({ name }: { name: string }) => props[name]),
    getPropertyValues: vi.fn(() => props),
    updatePropertyValue: vi.fn<ElyraController['updatePropertyValue']>(),
    setSaveButtonDisable: vi.fn<NonNullable<ElyraController['setSaveButtonDisable']>>(),
  };
}

describe('Custom operator panels in read-only mode', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('ACLPanelBody renders read-only JSON code block and toggle text without editable inputs', () => {
    const controller = makeReadOnlyController({
      provider_config: { resolve_inheritance: true },
      fail_on_error: true,
    });
    const { container } = renderWithProviders(<ACLPanelBody controller={controller} />);

    const jsonPre = document.getElementById('provider_config');
    expect(jsonPre?.tagName).toBe('PRE');
    expect(jsonPre?.textContent).toContain('"resolve_inheritance": true');

    const failOnErrorEl = document.getElementById('fail_on_error');
    expect(failOnErrorEl?.textContent).toBe('On');
    expect(container.querySelector('input, textarea, select')).toBeNull();
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('DocumentClassifierPanelBody renders read-only text values while keeping Accordion expandable', async () => {
    const controller = makeReadOnlyController(
      {
        provider: 'litellm',
        document_types: ['invoice'],
        confidence_threshold: 5,
        output_column: 'doc_type',
        include_confidence: true,
        include_reasoning: false,
        doc_column: 'content',
      },
      {
        operatorMetadata: {
          document_classifier: {
            attributes: {
              provider: { valid_values: ['litellm', 'watsonx'], default: 'litellm' },
            },
          },
        },
      }
    );

    const { container } = await act(async () =>
      renderWithProviders(<DocumentClassifierPanelBody controller={controller} />)
    );

    expect(document.getElementById('provider')?.textContent).toBe('litellm');
    expect(document.getElementById('confidence_threshold')?.textContent).toBe('5');
    expect(document.getElementById('output_column')?.textContent).toBe('doc_type');
    expect(document.getElementById('include_confidence')?.textContent).toBe('On');
    expect(document.getElementById('include_reasoning')?.textContent).toBe('Off');
    expect(document.getElementById('doc_column')?.textContent).toBe('content');
    expect(container.querySelector('input, textarea, select')).toBeNull();

    // Accordion buttons stay enabled for read-only inspection
    const accordionBtns = document.querySelectorAll('.cds--accordion__heading') as NodeListOf<HTMLButtonElement>;
    expect(accordionBtns.length).toBeGreaterThan(0);
    for (const btn of accordionBtns) {
      expect(btn.disabled).toBe(false);
    }
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('PiiAndHapPanelBody renders read-only text values while keeping Accordion enabled', () => {
    const controller = makeReadOnlyController(
      {
        expected_redactions: ['PII', 'HAP'],
        redaction: true,
        hap_redaction: true,
        provider: 'litellm',
      },
      {
        operatorMetadata: {
          pii_and_hap: {
            attributes: {
              provider: { valid_values: ['litellm', 'watsonx'] },
            },
          },
        },
      }
    );
    const { container } = renderWithProviders(<PiiAndHapPanelBody controller={controller} />);

    expect(document.getElementById('redaction')?.textContent).toBe('On');
    expect(document.getElementById('redaction_character')?.textContent).toBeTruthy();
    expect(document.getElementById('pii_threshold')?.textContent).toBeTruthy();
    expect(document.getElementById('display_pii')?.textContent).toMatch(/^(On|Off)$/);
    expect(document.getElementById('hap_redaction')?.textContent).toBe('On');
    expect(document.getElementById('hap_redaction_character')?.textContent).toBeTruthy();
    expect(document.getElementById('hap_threshold')?.textContent).toBeTruthy();
    expect(container.querySelector('input, textarea, select')).toBeNull();

    const accordionHeading = document.querySelector('.cds--accordion__heading') as HTMLButtonElement;
    expect(accordionHeading.disabled).toBe(false);
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('IngestSourcePanelBody renders read-only values and read-only ListInput while keeping Accordion enabled', () => {
    const controller = makeReadOnlyController({
      provider: 'filesystem',
      provider_config: { paths: ['/docs'] },
      max_files: 50,
      include_filter: ['pdf'],
      exclude_filter: ['txt'],
      ignore_hidden_files: true,
    });
    const { container } = renderWithProviders(<IngestSourcePanelBody controller={controller} />, {
      preloadedState: {
        operators: {
          metadata: {
            ingest_source: {
              label: 'Ingest Source',
              category: 'Ingest',
              description: null,
              features: {},
              required_features: [],
              attributes: {
                provider: { type: 'string', valid_values: ['filesystem', 's3'], default: 'filesystem' },
                provider_config: {
                  type: 'object',
                  providers: {
                    filesystem: {
                      type: 'object',
                      properties: {
                        paths: { type: 'list', name: 'Paths', description: 'Input paths' },
                      },
                    },
                  },
                },
              },
            },
          },
          featureOptions: {},
          nodeFeatures: {},
          loading: false,
          featuresLoading: false,
          error: null,
        },
      },
    });

    expect(document.getElementById('provider')?.textContent).toBe('Local filesystem');
    expect(screen.getByText('/docs')).toBeInTheDocument();
    expect(document.getElementById('max_files')?.textContent).toBe('50');
    expect(document.getElementById('ignore_hidden_files')?.textContent).toBe('On');
    expect(container.querySelector('input, textarea, select')).toBeNull();
    expect((document.querySelector('.cds--accordion__heading') as HTMLButtonElement).disabled).toBe(false);
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('ReadabilityPanelBody renders read-only selected metrics without editable combobox', () => {
    const controller = makeReadOnlyController({
      readability_score_list: ['flesch_ease_textstat'],
    });
    const { container } = renderWithProviders(<ReadabilityPanelBody controller={controller} />);

    expect(screen.queryByRole('combobox')).toBeNull();
    expect(container.textContent).toContain('Flesch Reading Ease');
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('ExtractPanelBody renders read-only values, masks raw secrets, renders non-dismissible tags, and keeps Accordion expandable', () => {
    const controller = makeReadOnlyController({
      text_extraction: {
        provider: 'docling_serve',
        provider_config: {
          base_url: 'http://localhost:5001',
          api_key: 'super-secret-value', // pragma: allowlist secret
          do_ocr: true,
          ocr_languages: ['en', 'fr'],
        },
      },
      entity_extraction: { provider: 'none' },
      max_workers: 4,
      use_processes: false,
    });
    const { container } = renderWithProviders(<ExtractPanelBody controller={controller} />);

    expect(document.getElementById('text_provider')?.textContent).toBe('Docling Serve');
    expect(document.getElementById('serve_base_url')?.textContent).toBe('http://localhost:5001');
    // Raw secret must be masked and never appear in the DOM
    expect(document.getElementById('serve_api_key')?.textContent).toBe('••••••••');
    expect(container.textContent).not.toContain('super-secret-value');
    expect(document.getElementById('serve_do_ocr')?.textContent).toBe('On');
    expect(screen.getByText('en')).toBeInTheDocument();
    expect(screen.getByText('fr')).toBeInTheDocument();
    expect(document.getElementById('max_workers')?.textContent).toBe('4');
    expect(document.getElementById('use_processes')?.textContent).toBe('Off');
    expect(container.querySelector('input, textarea, select')).toBeNull();

    // Accordion headers remain enabled
    const accordionHeadings = document.querySelectorAll('.cds--accordion__heading') as NodeListOf<HTMLButtonElement>;
    expect(accordionHeadings.length).toBeGreaterThan(0);
    for (const heading of accordionHeadings) {
      expect(heading.disabled).toBe(false);
    }
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('StorageOutputPanelBody renders read-only values and non-dismissible tags while keeping Accordion expandable', () => {
    const controller = makeReadOnlyController({
      mode: 'processed_content',
      destination_config: {
        provider: 'google_drive',
        provider_config: {
          folder_id: 'folder-1',
          scopes: ['https://www.googleapis.com/auth/drive'],
          chunk_size_mb: 5,
          create_dirs: true,
        },
      },
    });
    const { container } = renderWithProviders(<StorageOutputPanelBody controller={controller} />);

    expect(document.getElementById('mode')?.textContent).toBeTruthy();
    expect(document.getElementById('destination_provider')?.textContent).toBeTruthy();
    expect(document.getElementById('gd_folder_id')?.textContent).toBe('folder-1');
    expect(document.getElementById('gd_service_account_path')?.textContent).toBe('-');
    expect(document.getElementById('gd_credentials_path')?.textContent).toBe('-');
    expect(screen.getByText('https://www.googleapis.com/auth/drive')).toBeInTheDocument();
    expect(document.getElementById('gd_chunk_size_mb')?.textContent).toBe('5');
    expect(document.getElementById('gd_create_dirs')?.textContent).toBe('On');
    expect(container.querySelector('input, textarea, select')).toBeNull();
    expect((document.querySelector('.cds--accordion__heading') as HTMLButtonElement).disabled).toBe(false);
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('AnnotationFilterPanelBody hides Add/Update and Delete buttons while keeping Maximize + CriteriaFullViewTearsheet enabled', () => {
    const controller = makeReadOnlyController(
      {
        criteria_json: {
          logical_operator: 'AND',
          criteria_list: [{ id: 'c1', variable: 'lang', operator: '=', value: 'en' }],
        },
      },
      {
        nodeFeatureMap: {
          'node-1': {
            input_features: {
              lang: { name: 'lang', type: 'string', description: 'Language' },
            },
          },
        },
      }
    );
    renderWithProviders(<AnnotationFilterPanelBody controller={controller} />);

    expect(screen.queryByRole('button', { name: /update criteria/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /delete/i })).toBeNull();

    // Maximize button remains enabled and opens CriteriaFullViewTearsheet
    const expandBtn = screen.getByRole('button', { name: /expand view/i }) as HTMLButtonElement;
    expect(expandBtn.disabled).toBe(false);
    fireEvent.click(expandBtn);
    expect(screen.getAllByText(/lang/i).length).toBeGreaterThan(0);
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('ConditionBuilderTearsheet disables inputs and Save action in readOnly mode', () => {
    const onSave = vi.fn();
    renderWithProviders(
      <ConditionBuilderTearsheet
        open
        readOnly
        onClose={vi.fn()}
        onSave={onSave}
        initialConditions={[{ id: 'c1', variable: 'score', operator: '>', value: '0.5' }]}
        initialLogicalOperator="AND"
        initialAdvancedExpression=""
        features={{ score: { name: 'score', type: 'float', description: 'Score' } as any }}
      />
    );

    const saveBtn = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement;
    expect(saveBtn.disabled).toBe(true);
    fireEvent.click(saveBtn);
    expect(onSave).not.toHaveBeenCalled();

    const numInput = document.getElementById('num-c1') as HTMLInputElement;
    expect(numInput.disabled).toBe(true);
  });

  it('MergingPanelBody renders read-only merge values, never calls setSaveButtonDisable(false), and keeps Preview tearsheet usable', async () => {
    const controller = makeReadOnlyController({
      merge_type: 'columns',
      column_option: 'inner_join',
    });

    const { container, unmount } = renderWithProviders(<MergingPanelBody controller={controller} />);

    expect(document.getElementById('merge-type')?.textContent).toBeTruthy();
    expect(document.getElementById('merge-column-option')?.textContent).toBeTruthy();
    expect(container.querySelector('input, textarea, select')).toBeNull();

    // Preview button remains enabled and opens preview tearsheet with interactive preview dropdown
    const previewBtn = screen.getByRole('button', { name: /preview with sample data/i }) as HTMLButtonElement;
    expect(previewBtn.disabled).toBe(false);
    await act(async () => { fireEvent.click(previewBtn); });

    const previewDropdownBtn = document.querySelector('#merge-preview-type button') as HTMLButtonElement;
    expect(previewDropdownBtn.disabled).toBe(false);

    unmount();
    expect(controller.setSaveButtonDisable).not.toHaveBeenCalledWith(false);
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('VectorDBPanelBody renders read-only values, disables row selection, and relabels Edit to View feature mappings', () => {
    const controller = makeReadOnlyController({
      provider: 'opensearch',
      provider_config: { host: 'localhost', port: 9200, index_name: 'my_index', timeout: 30 },
      feature_mappings: [
        { feature_name: 'content', mapped_column_name: 'text', is_mandatory: true },
        { feature_name: 'author', mapped_column_name: 'author_col', is_mandatory: false },
      ],
    });
    renderWithProviders(<VectorDBPanelBody controller={controller} />);

    expect(document.getElementById('vectordb-provider-dropdown')?.textContent).toBeTruthy();
    expect(document.getElementById('opensearch-host')?.textContent).toBe('localhost');
    expect(document.getElementById('opensearch-port')?.textContent).toBe('9200');
    expect(document.getElementById('opensearch-use-ssl')?.textContent).toMatch(/^(On|Off)$/);
    expect(document.getElementById('vectordb-provider-config-textarea')?.tagName).toBe('PRE');

    // Summary table relabels Edit -> View feature mappings and keeps it enabled
    const viewBtn = screen.getByRole('button', { name: /view feature mappings/i }) as HTMLButtonElement;
    expect(viewBtn.disabled).toBe(false);
    // Row selection checkboxes are disabled in read-only mode
    expect((document.getElementById('summary-select-author') as HTMLInputElement).disabled).toBe(true);
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('VectorDBPanelBody disables empty-state Add button in read-only mode', () => {
    const controller = makeReadOnlyController({
      provider: 'opensearch',
      provider_config: { host: 'localhost', port: 9200 },
      feature_mappings: [],
    });
    renderWithProviders(<VectorDBPanelBody controller={controller} />);

    const addBtn = screen.getByRole('button', { name: /add feature mappings/i }) as HTMLButtonElement;
    expect(addBtn.disabled).toBe(true);
  });

  it('VectorDBPanelBody renders read-only Weaviate connection and auth fields and masks API key', () => {
    const controller = makeReadOnlyController({
      provider: 'weaviate',
      provider_config: {
        connection_type: 'custom',
        host: 'localhost',
        port: 8080,
        secure: false,
        grpc_host: 'grpc.local',
        grpc_port: 50051,
        auth_type: 'api_key',
        api_key: 'weaviate-secret-key', // pragma: allowlist secret
      },
      feature_mappings: [],
    });
    const { container } = renderWithProviders(<VectorDBPanelBody controller={controller} />);

    expect(document.getElementById('weaviate-connection-type')?.textContent).toBeTruthy();
    expect(document.getElementById('weaviate-host')?.textContent).toBe('localhost');
    expect(document.getElementById('weaviate-port')?.textContent).toBe('8080');
    expect(document.getElementById('weaviate-secure')?.textContent).toBe('Off');
    expect(document.getElementById('weaviate-grpc-host')?.textContent).toBe('grpc.local');
    expect(document.getElementById('weaviate-grpc-port')?.textContent).toBe('50051');
    expect(document.getElementById('weaviate-grpc-secure')?.textContent).toBeTruthy();
    expect(document.getElementById('weaviate-auth-type')?.textContent).toBeTruthy();
    expect(document.getElementById('weaviate-api-key')?.textContent).toBe('••••••••');
    expect(container.textContent).not.toContain('weaviate-secret-key');
    expect(document.getElementById('weaviate-api-key-vault-toggle')).toBeNull();
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('VectorDBFeatureMappingTearsheet renders Close-only footer and disables all editing controls in readOnly mode', async () => {
    const onSave = vi.fn();
    await act(async () => {
      renderWithProviders(
        <VectorDBFeatureMappingTearsheet
          open
          readOnly
          readOnlyReason={READ_ONLY_REASON}
          onClose={vi.fn()}
          onSave={onSave}
          providerCfg={getProviderConfig('opensearch')}
          provider="opensearch"
          savedResourceName="my_index"
          currentFeatureMappings={[
            { feature_name: 'content', mapped_column_name: 'text', is_mandatory: true },
            { feature_name: 'author', mapped_column_name: 'author_col', is_mandatory: false },
          ]}
          pipelineFlow={{ pipelines: [{ nodes: [] }] }}
          nodeId="node-1"
          parsedProviderConfig={{ host: 'localhost', port: 9200 }}
          vectorSimilarityOptions={['cosine', 'l2']}
          savedVectorSimilarity="cosine"
          engineOptions={['faiss', 'lucene']}
          savedEngine="faiss"
          addSparseVector={false}
        />
      );
    });

    expect(screen.getAllByText('View feature mappings').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
    expect(screen.getAllByRole('button', { name: 'Close' }).length).toBeGreaterThan(0);
    expect((document.getElementById('col-input-author') as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: /add feature mappings/i }) as HTMLButtonElement).disabled).toBe(true);
    expect(onSave).not.toHaveBeenCalled();
  });

  it('KeywordCountPanelBody renders read-only ListInput and field values across modes while keeping Accordion expandable', () => {
    const literalController = makeReadOnlyController({
      keywords: ['contract', 'invoice'],
      match_mode: 'literal',
      case_sensitive: true,
      whole_word: true,
      unicode_normalization: 'NFC',
      allow_overlapping: false,
      doc_column: 'content',
    });
    const { container, unmount } = renderWithProviders(<KeywordCountPanelBody controller={literalController} />);

    expect(screen.getByText('contract')).toBeInTheDocument();
    expect(screen.getByText('invoice')).toBeInTheDocument();
    expect(document.getElementById('keyword-count-match-mode')?.textContent).toBeTruthy();
    expect(document.getElementById('keyword-count-case-sensitive')?.textContent).toBe('On');
    expect(document.getElementById('keyword-count-whole-word')?.textContent).toBe('On');
    expect(document.getElementById('keyword-count-unicode-normalization')?.textContent).toBe(
      'NFC (Canonical composition)'
    );
    expect(document.getElementById('keyword-count-allow-overlapping')?.textContent).toBe('Off');
    expect(document.getElementById('keyword-count-doc-column')?.textContent).toBe('content');
    expect(container.querySelector('input, textarea, select')).toBeNull();
    // Accordion remains expandable
    expect((document.querySelector('.cds--accordion__heading') as HTMLButtonElement).disabled).toBe(false);
    expect(literalController.updatePropertyValue).not.toHaveBeenCalled();
    unmount();

    const stemController = makeReadOnlyController({
      keywords: ['run'],
      match_mode: 'stem',
      language: 'english',
    });
    const { unmount: unmountStem } = renderWithProviders(<KeywordCountPanelBody controller={stemController} />);
    expect(document.getElementById('keyword-count-language')?.textContent).toBeTruthy();
    expect(stemController.updatePropertyValue).not.toHaveBeenCalled();
    unmountStem();

    const lemmaController = makeReadOnlyController({
      keywords: ['run'],
      match_mode: 'lemma',
      lemmatizer_model: 'en_core_web_sm',
    });
    renderWithProviders(<KeywordCountPanelBody controller={lemmaController} />);
    expect(document.getElementById('keyword-count-lemmatizer-model')?.textContent).toBe('en_core_web_sm');
    expect(lemmaController.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('DocQualityPanelBody and EdedupPanelBody render plain text without InlineNotification in read-only mode', () => {
    const controller = makeReadOnlyController();

    const { container: dqContainer } = renderWithProviders(
      <DocQualityPanelBody controller={controller} />
    );
    expect(dqContainer.querySelector('.cds--inline-notification')).toBeNull();
    expect(screen.getByText('No configuration required')).toBeInTheDocument();

    const { container: edContainer } = renderWithProviders(
      <EdedupPanelBody controller={controller} />
    );
    expect(edContainer.querySelector('.cds--inline-notification')).toBeNull();
  });

  it('StorageOutputPanelBody skips legacy credentials migration and shows read-only error notice for string credentials', () => {
    const legacyObjController = makeReadOnlyController({
      mode: 'processed_content',
      destination_config: {
        provider: 's3',
        credentials: { access_key: 'legacy-key' }, // pragma: allowlist secret
        provider_config: { bucket: 'my-bucket' },
      },
    });
    const { unmount } = renderWithProviders(
      <StorageOutputPanelBody controller={legacyObjController} />
    );
    expect(legacyObjController.updatePropertyValue).not.toHaveBeenCalled();
    unmount();

    const stringCredsController = makeReadOnlyController({
      mode: 'processed_content',
      destination_config: {
        provider: 's3',
        credentials: 'vault://legacy-s3-creds',
        provider_config: { bucket: 'my-bucket' },
      },
    });
    const { container } = renderWithProviders(
      <StorageOutputPanelBody controller={stringCredsController} />
    );
    expect(stringCredsController.updatePropertyValue).not.toHaveBeenCalled();
    expect(container.querySelector('.cds--inline-notification--error')).not.toBeNull();
    expect(
      screen.getByText(/Contact the flow owner or an administrator to update it/i)
    ).toBeInTheDocument();
    // Confirm hideLabel={readOnly} renders exactly one label per VaultInput field in S3 mode
    expect(screen.getAllByText('Access key')).toHaveLength(1);
    expect(screen.getAllByText('Secret key')).toHaveLength(1);
  });

  it('ExtractPanelBody renders max_doc_chars in read-only mode (including legacy key fallback)', () => {
    const controller = makeReadOnlyController({
      text_extraction: { provider: 'docling_library' },
      entity_extraction: {
        provider: 'litellm',
        max_doc_chars: 12000,
      },
    });
    const { unmount } = renderWithProviders(<ExtractPanelBody controller={controller} />);
    expect(document.getElementById('entity_max_doc_chars')?.textContent).toBe('12000');
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
    unmount();

    const legacyController = makeReadOnlyController({
      text_extraction: { provider: 'docling_library' },
      entity_extraction: {
        provider: 'litellm',
        entity_max_doc_chars: 8000,
      },
    });
    renderWithProviders(<ExtractPanelBody controller={legacyController} />);
    expect(document.getElementById('entity_max_doc_chars')?.textContent).toBe('8000');
    expect(legacyController.updatePropertyValue).not.toHaveBeenCalled();
  });

  it('EmbeddingsPanelBody skips getProviderModels request in read-only mode', () => {
    const controller = makeReadOnlyController({
      provider: 'ollama',
      model_name: 'nomic-embed-text',
      provider_config: { api_base: 'http://localhost:11434' },
    });
    renderWithProviders(<EmbeddingsPanelBody controller={controller} />);

    expect(getProviderModels).not.toHaveBeenCalled();
    expect(controller.updatePropertyValue).not.toHaveBeenCalled();
  });
});
