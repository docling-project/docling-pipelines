import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  editTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.editTitle',
    defaultMessage: 'Edit feature mappings',
  },
  addTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.addTitle',
    defaultMessage: 'Add feature mappings',
  },
  description: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.description',
    defaultMessage: 'Configure the target {resource_label} and map pipeline features to its columns',
  },
  save: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.save',
    defaultMessage: 'Save',
  },
  cancel: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.cancel',
    defaultMessage: 'Cancel',
  },
  errorTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.errorTitle',
    defaultMessage: 'Error',
  },
  loadResourcesError: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.loadResourcesError',
    defaultMessage: 'Failed to load available resources. Check your connection settings and try again.',
  },
  loadResourceDetailsError: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.loadResourceDetailsError',
    defaultMessage: 'Failed to load details for the selected resource. Try again or choose a different one.',
  },
  loadNewResourceMappingsError: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.loadNewResourceMappingsError',
    defaultMessage: 'Failed to load feature mappings for new resource. Try again.',
  },
  reloadMappingsError: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.reloadMappingsError',
    defaultMessage: 'Failed to reload feature mappings. Try again.',
  },
  readOnlyNotice: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.readOnlyNotice',
    defaultMessage:
      '{similarity_label}{has_engine, select, true {, engine,} other {}} and dimension size are fixed by the existing {resource_label} and cannot be changed.',
  },
  searchOrSelectResource: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.searchOrSelectResource',
    defaultMessage: 'Search or select a {resource_label} name',
  },
  enterNewResourceName: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.enterNewResourceName',
    defaultMessage: 'Enter a new {resource_label} name',
  },
  newResourceNamePlaceholder: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.newResourceNamePlaceholder',
    defaultMessage: 'e.g. my_{resource_label}',
  },
  newResourceNameExamplePlaceholder: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.newResourceNameExamplePlaceholder',
    defaultMessage: 'e.g. {example}',
  },
  engine: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.engine',
    defaultMessage: 'Engine',
  },
  selectEngine: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.selectEngine',
    defaultMessage: 'Select engine',
  },
  dimensionSize: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.dimensionSize',
    defaultMessage: 'Dimension size',
  },
  selectSimilarity: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.selectSimilarity',
    defaultMessage: 'Select {similarity_label}',
  },
  sparseVectorLabel: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.sparseVectorLabel',
    defaultMessage: 'Compute sparse vectors for hybrid search',
  },
  bm25Label: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.bm25Label',
    defaultMessage: 'Enable sparse (BM25) keyword retrieval',
  },
  bm25Tooltip: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.bm25Tooltip',
    defaultMessage:
      'Uses BM25 keyword matching on the indexed content field (sparse search), without generating or storing separate sparse vectors. Combine with dense vector search for hybrid search.',
  },
  createNew: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.createNew',
    defaultMessage: 'Create new',
  },
  nameRequired: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.nameRequired',
    defaultMessage: 'Name is required',
  },
  nameMustStartWithLetter: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.nameMustStartWithLetter',
    defaultMessage: 'Name must start with a letter or underscore',
  },
  nameOnlyLettersNumbersUnderscores: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.nameOnlyLettersNumbersUnderscores',
    defaultMessage: 'Only letters, numbers, and underscores are allowed',
  },
  weaviateCollectionNameInvalid: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.weaviateCollectionNameInvalid',
    defaultMessage:
      'Name must start with an uppercase letter and contain only letters, numbers, and underscores',
  },
  nameAlreadyExists: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.nameAlreadyExists',
    defaultMessage: '"{name}" already exists — choose a different name',
  },
  unsupportedTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.unsupportedTitle',
    defaultMessage: 'Unsupported {resource_label}',
  },
  unsupportedCollectionSubtitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.unsupportedCollectionSubtitle',
    defaultMessage:
      'The selected {resource_label} is not compatible since it does not have a vector field configured. Select another {resource_label} or create a new one.',
  },
  unsupportedReasonSubtitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.unsupportedReasonSubtitle',
    defaultMessage: 'The selected {resource_label} cannot be used: {reason}.',
  },
  enrichmentFailed: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.enrichmentFailed',
    defaultMessage: 'Could not read from the vector database: {reason}',
  },
  mappingError: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.mappingError',
    defaultMessage: 'Correct the feature mappings before saving: {reason}.',
  },
  mappingErrorWithoutReason: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.mappingErrorWithoutReason',
    defaultMessage: 'Correct the feature mappings before saving.',
  },
  unsupportedIndexSubtitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.unsupportedIndexSubtitle',
    defaultMessage:
      'The selected {resource_label} is not compatible since it does not have a dense vector field with indexing enabled on that field. Select another {resource_label} or create a new one.',
  },
  metricL2: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricL2',
    defaultMessage: 'Euclidean distance',
  },
  metricL2Milvus: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricL2Milvus',
    defaultMessage: 'Euclidean distance (L2)',
  },
  metricCosine: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricCosine',
    defaultMessage: 'Cosine similarity',
  },
  metricInnerProduct: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricInnerProduct',
    defaultMessage: 'Inner product',
  },
  metricIPMilvus: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricIPMilvus',
    defaultMessage: 'Inner product (IP)',
  },
  metricBM25: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricBM25',
    defaultMessage: 'BM25 (sparse)',
  },
  metricHamming: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricHamming',
    defaultMessage: 'Hamming distance',
  },
  metricSingleStoreDotProduct: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricSingleStoreDotProduct',
    defaultMessage: 'DOT_PRODUCT',
  },
  metricSingleStoreEuclideanDistance: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricSingleStoreEuclideanDistance',
    defaultMessage: 'EUCLIDEAN_DISTANCE',
  },
  singlestoreTableNameInvalid: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.singlestoreTableNameInvalid',
    defaultMessage:
      'Name must have at most 64 characters, start with a letter or underscore, and contain only letters, numbers, and underscores',
  },
  fullTextTooltip: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.fullTextTooltip',
    defaultMessage:
      'Adds a full-text index on the content column and ranks matches with BM25 (sparse search), without generating or storing separate sparse vectors. Combine with dense vector search for hybrid search.',
  },
  metricDot: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricDot',
    defaultMessage: 'Dot product',
  },
  metricL2Squared: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricL2Squared',
    defaultMessage: 'Squared Euclidean distance',
  },
  metricManhattan: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricManhattan',
    defaultMessage: 'Manhattan distance',
  },
  metricJaccard: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricJaccard',
    defaultMessage: 'Jaccard distance',
  },
  engineFaiss: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.engineFaiss',
    defaultMessage: 'Faiss',
  },
  engineLucene: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.engineLucene',
    defaultMessage: 'Lucene',
  },
  engineNmslib: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.engineNmslib',
    defaultMessage: 'NMSLIB',
  },
  engineJvector: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.engineJvector',
    defaultMessage: 'jVector',
  },
  spaceTypeLabel: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.spaceTypeLabel',
    defaultMessage: 'Space type',
  },
  metricTypeLabel: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.metricTypeLabel',
    defaultMessage: 'Metric type',
  },
  algorithmLabel: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.algorithmLabel',
    defaultMessage: 'Algorithm',
  },
  indexTypeLabel: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.indexTypeLabel',
    defaultMessage: 'Index type',
  },
  selectIndexType: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.selectIndexType',
    defaultMessage: 'Select {index_type_label}',
  },
  indexTypeInvalid: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.indexTypeInvalid',
    defaultMessage: '"{value}" is not available for this configuration. Select a different {index_type_label} to save.',
  },
  indexParametersResetNotice: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.indexParametersResetNotice',
    defaultMessage: 'Index parameters will be reset because the {index_type_label} changed.',
  },
  legacyIndexTypeRemoved: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.legacyIndexTypeRemoved',
    defaultMessage: 'The saved {index_type_label} "{value}" is not supported and will be removed when you save.',
  },
  mixedVectorFeaturesNotice: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.mixedVectorFeaturesNotice',
    defaultMessage:
      'The selected index applies to the vector field it fits. The other vector field uses a default index: HNSW with L2 for dense vectors, or BIN_FLAT with HAMMING for binary vectors.',
  },
  distanceMetricLabel: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.distanceMetricLabel',
    defaultMessage: 'Distance metric',
  },
  resourceIndex: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.resourceIndex',
    defaultMessage: 'index',
  },
  resourceCollection: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.VectorDBFeatureMappingTearsheet.resourceCollection',
    defaultMessage: 'collection',
  },
});
