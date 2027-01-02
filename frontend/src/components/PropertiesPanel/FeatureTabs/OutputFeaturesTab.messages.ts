import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  downstreamTooltip: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.downstreamTooltip',
    defaultMessage: 'Unselect features if you don\'t want them to be used by downstream nodes in the flow.',
  },
  downstreamUse: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.downstreamUse',
    defaultMessage: 'Downstream use',
  },
  emptyTitle: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.emptyTitle',
    defaultMessage: 'No output features available',
  },
  emptySubtitle: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.emptySubtitle',
    defaultMessage: 'There are currently no output features for this node.',
  },
  outputFeature: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.outputFeature',
    defaultMessage: 'Output feature',
  },
  columnName: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.columnName',
    defaultMessage: 'Column name',
  },
  type: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.type',
    defaultMessage: 'Type',
  },
  description: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.description',
    defaultMessage: 'Description',
  },
  enableDownstreamUse: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.enableDownstreamUse',
    defaultMessage: 'Enable downstream use for {name}',
  },
  tabDescription: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.tabDescription',
    defaultMessage: 'Review features produced by this node. Unchecked features will not be passed to downstream nodes.',
  },
  searchPlaceholder: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.searchPlaceholder',
    defaultMessage: 'Search features',
  },
  expandTable: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.expandTable',
    defaultMessage: 'Expand table',
  },
  tearsheetTitle: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.tearsheetTitle',
    defaultMessage: 'Output features',
  },
  save: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.save',
    defaultMessage: 'Save',
  },
  cancel: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.cancel',
    defaultMessage: 'Cancel',
  },
  close: {
    id: 'src.components.PropertiesPanel.FeatureTabs.OutputFeaturesTab.close',
    defaultMessage: 'Close',
  },
});
