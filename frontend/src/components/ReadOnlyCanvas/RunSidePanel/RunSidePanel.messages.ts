import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  panelTitle: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.panelTitle',
    defaultMessage: 'Execution Details',
  },
  close: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.close',
    defaultMessage: 'Close',
  },
  tabLogDetails: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.tabLogDetails',
    defaultMessage: 'Log',
  },
  tabNodeSummary: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.tabNodeSummary',
    defaultMessage: 'Node summary and output',
  },
  nodeSummaryEmpty: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.nodeSummaryEmpty',
    defaultMessage: 'Select a node to view details',
  },
  copyToClipboard: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.copyToClipboard',
    defaultMessage: 'Copy to clipboard',
  },
  copied: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.copied',
    defaultMessage: 'Copied',
  },
});
