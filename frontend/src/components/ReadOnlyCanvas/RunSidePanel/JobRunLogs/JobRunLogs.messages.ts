import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  runError: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.JobRunLogs.runError',
    defaultMessage: 'Run error',
  },
  downloadLog: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.JobRunLogs.downloadLog',
    defaultMessage: 'Download log',
  },
  errorTitle: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.JobRunLogs.errorTitle',
    defaultMessage: 'Run job failed',
  },
  errorSubtitle: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.JobRunLogs.errorSubtitle',
    defaultMessage: 'Check your configuration and try again',
  },
  showDetailedLogs: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.JobRunLogs.showDetailedLogs',
    defaultMessage: 'Show detailed logs',
  },
  copyToClipboard: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.JobRunLogs.copyToClipboard',
    defaultMessage: 'Copy to clipboard',
  },
  copied: {
    id: 'src.components.ReadOnlyCanvas.RunSidePanel.JobRunLogs.copied',
    defaultMessage: 'Copied',
  },
});
