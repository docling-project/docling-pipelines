import { defineMessages, type MessageDescriptor } from 'react-intl';
import { OPERATOR_ERROR_CODES } from '@/constants/operators';

export const messages = defineMessages({
  displayName: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.displayName',
    defaultMessage: 'Display name',
  },
  editDisplayName: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.editDisplayName',
    defaultMessage: 'Edit display name',
  },
  tabsAriaLabel: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.tabsAriaLabel',
    defaultMessage: 'properties-panel-tabs',
  },
  configurationTab: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.configurationTab',
    defaultMessage: 'Configuration',
  },
  inputTab: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.inputTab',
    defaultMessage: 'Input',
  },
  outputTab: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.outputTab',
    defaultMessage: 'Output',
  },
  configurationPlaceholder: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.configurationPlaceholder',
    defaultMessage: 'Configuration parameters will be displayed here',
  },
  loadingConfiguration: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.loadingConfiguration',
    defaultMessage: 'Loading configuration parameters...',
  },
  defaultLoadError: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.defaultLoadError',
    defaultMessage: 'Failed to load operator configuration',
  },
  errorOperatorMetadataFetchFailed: {
    id: 'src.components.PropertiesPanel.CommonPropertiesPanel.errorOperatorMetadataFetchFailed',
    defaultMessage: 'Failed to load operator configuration',
  },
});

export const errorMessagesByCode: Record<string, MessageDescriptor> = {
  [OPERATOR_ERROR_CODES.OPERATOR_METADATA_FETCH_FAILED]: messages.errorOperatorMetadataFetchFailed,
};

export function getErrorMessageForCode(code: string | null): MessageDescriptor {
  if (code && errorMessagesByCode[code]) {
    return errorMessagesByCode[code];
  }
  return messages.defaultLoadError;
}
