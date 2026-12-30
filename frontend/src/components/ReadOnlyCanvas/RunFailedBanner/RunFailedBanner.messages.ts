import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  title: {
    id: 'src.components.ReadOnlyCanvas.RunFailedBanner.title',
    defaultMessage: 'Run failed',
  },
  subtitle: {
    id: 'src.components.ReadOnlyCanvas.RunFailedBanner.subtitle',
    defaultMessage: 'This run encountered one or more pipeline-level errors. View the logs for details.',
  },
  view: {
    id: 'src.components.ReadOnlyCanvas.RunFailedBanner.view',
    defaultMessage: 'View',
  },
});
