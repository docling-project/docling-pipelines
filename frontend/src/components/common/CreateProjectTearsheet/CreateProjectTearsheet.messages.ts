import { defineMessages } from 'react-intl';

export const messages = defineMessages({
  modalTitle: {
    id: 'src.components.common.CreateProjectTearsheet.modalTitle',
    defaultMessage: 'Create project and add flow',
  },
  stepProject: {
    id: 'src.components.common.CreateProjectTearsheet.stepProject',
    defaultMessage: 'Create project',
  },
  stepFlow: {
    id: 'src.components.common.CreateProjectTearsheet.stepFlow',
    defaultMessage: 'Create flow',
  },
  stepFlowOptional: {
    id: 'src.components.common.CreateProjectTearsheet.stepFlowOptional',
    defaultMessage: 'Optional',
  },
  projectHeading: {
    id: 'src.components.common.CreateProjectTearsheet.projectHeading',
    defaultMessage: 'Define project details',
  },
  flowHeading: {
    id: 'src.components.common.CreateProjectTearsheet.flowHeading',
    defaultMessage: 'Define flow details (optional)',
  },
  flowNameDuplicate: {
    id: 'src.components.common.CreateProjectTearsheet.flowNameDuplicate',
    defaultMessage: 'A flow with this name already exists. Please choose a unique name.',
  },
  nameLabel: {
    id: 'src.components.common.CreateProjectTearsheet.nameLabel',
    defaultMessage: 'Name',
  },
  namePlaceholder: {
    id: 'src.components.common.CreateProjectTearsheet.namePlaceholder',
    defaultMessage: 'Enter name',
  },
  nameDuplicate: {
    id: 'src.components.common.CreateProjectTearsheet.nameDuplicate',
    defaultMessage: 'A project with this name already exists. Please choose a unique name.',
  },
  nameRequired: {
    id: 'src.components.common.CreateProjectTearsheet.nameRequired',
    defaultMessage: 'Name is required',
  },
  descriptionLabel: {
    id: 'src.components.common.CreateProjectTearsheet.descriptionLabel',
    defaultMessage: 'Description (optional)',
  },
  descriptionPlaceholder: {
    id: 'src.components.common.CreateProjectTearsheet.descriptionPlaceholder',
    defaultMessage: 'Enter description',
  },
  tagsHelperText: {
    id: 'src.components.common.CreateProjectTearsheet.tagsHelperText',
    defaultMessage: 'Add tags to make flows easier to find. To add tags, separate them with commas and press Enter.',
  },
  cancel: {
    id: 'src.components.common.CreateProjectTearsheet.cancel',
    defaultMessage: 'Cancel',
  },
  back: {
    id: 'src.components.common.CreateProjectTearsheet.back',
    defaultMessage: 'Back',
  },
  next: {
    id: 'src.components.common.CreateProjectTearsheet.next',
    defaultMessage: 'Next',
  },
  create: {
    id: 'src.components.common.CreateProjectTearsheet.create',
    defaultMessage: 'Create',
  },
  creating: {
    id: 'src.components.common.CreateProjectTearsheet.creating',
    defaultMessage: 'Creating...',
  },
});
