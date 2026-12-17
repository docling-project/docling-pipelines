/**
 * Encapsulates Elyra's CommonProperties component and its associated callbacks,
 * validation listeners, and properties configuration.
 */

import { useCallback, useMemo, useRef, type JSX } from 'react';
import { Button } from '@carbon/react';
import { useIntl } from 'react-intl';
import {
  type CanvasController,
  type CommonPropertiesController,
  type CommonPropertiesProps,
  CommonProperties,
} from '@elyra/canvas';
import CommonPropertiesPanelWrapper from './CommonPropertiesPanelWrapper';
import { shouldDisableSave } from './saveValidation';
import { messages } from './CommonPropertiesWrapper.messages';
import styles from './CommonPropertiesWrapper.module.scss';
import { useAppSelector } from '@/hooks';
import { selectOperatorMetadata } from '@/selectors';
import type { OperatorFeature } from '@/types';

// Correcting Elyra's typing for getPropertyValues as it does not internally type `options` as optional
type PropertiesController = Omit<CommonPropertiesController, 'getPropertyValues'> & {
  getPropertyValues?(options?: {
    filterHiddenDisabled?: boolean;
    filterHiddenControls?: boolean;
    applyProperties?: boolean;
  }): unknown;
};

export interface CommonPropertiesWrapperProps {
  propertiesInfo: Record<string, unknown>;
  canvasController: CanvasController;
  selectedOperator: string;
  setIsDirty: (dirty: boolean) => void;
  onClose: () => void;
  readOnly?: boolean;
}

export function CommonPropertiesWrapper({
  propertiesInfo,
  canvasController,
  selectedOperator,
  setIsDirty,
  onClose,
  readOnly = false,
}: CommonPropertiesWrapperProps): JSX.Element {
  const intl = useIntl();
  const controllerRef = useRef<PropertiesController | null>(null);
  const operatorMetadata = useAppSelector(selectOperatorMetadata);

  const handleControllerHandler = useCallback(
    (propertiesController: CommonPropertiesController) => {
      controllerRef.current = propertiesController;
      if (readOnly) {
        propertiesController.setSaveButtonDisable?.(true);
      }
    },
    [readOnly]
  );

  const handleApplyPropertyChanges = useCallback(
    (propertySet: Record<string, unknown>, appData?: Record<string, unknown>) => {
      if (readOnly) {
        return;
      }
      const nodeId = (appData as { nodeId?: string } | undefined)?.nodeId;
      if (!nodeId || !canvasController) {
        return;
      }

      // Use setNodeParameters (targeted parameter update) rather than the broader
      // setNodeProperties(). The TS declaration is typed as array but the JS impl
      // dispatches the value as-is; a plain object works here.
      canvasController.setNodeParameters(
        nodeId,
        propertySet as unknown as Array<Record<string, unknown>>
      );

      setIsDirty(true);
    },
    [canvasController, setIsDirty, readOnly]
  );

  const handleClosePropertiesDialog = useCallback(() => {
    controllerRef.current = null;
    onClose();
  }, [onClose]);

  const handlePropertyListener = useCallback(
    (_data: unknown): void => {
      const controller = controllerRef.current;
      if (!controller) {
        return;
      }

      if (readOnly) {
        controller.setSaveButtonDisable?.(true);
        return;
      }

      const propertyValues = (controller.getPropertyValues?.() ?? {}) as Record<string, unknown>;
      const attrs: Record<string, OperatorFeature> =
        selectedOperator ? (operatorMetadata[selectedOperator]?.attributes ?? {}) : {};

      controller.setSaveButtonDisable?.(shouldDisableSave(selectedOperator, attrs, propertyValues));
    },
    [operatorMetadata, selectedOperator, readOnly]
  );

  const propertiesConfig = useMemo<CommonPropertiesProps['propertiesConfig']>(
    () => ({
      containerType: 'Custom',
      rightFlyout: true,
      applyPropertiesWithoutEdit: true,
      // Enable applyOnBlur in read-only mode so Elyra hides its default Cancel/Save
      // footer buttons (handleApplyPropertyChanges returns early when readOnly, so
      // blur never writes changes to the canvas).
      ...(readOnly ? { applyOnBlur: true } : {}),
    }),
    [readOnly]
  );

  const callbacks = useMemo<CommonPropertiesProps['callbacks']>(
    () => ({
      applyPropertyChanges: handleApplyPropertyChanges,
      closePropertiesDialog: handleClosePropertiesDialog,
      controllerHandler: handleControllerHandler,
      propertyListener: handlePropertyListener,
    }),
    [
      handleApplyPropertyChanges,
      handleClosePropertiesDialog,
      handleControllerHandler,
      handlePropertyListener,
    ]
  );

  const commonProperties = (
    <CommonProperties
      propertiesInfo={propertiesInfo as CommonPropertiesProps['propertiesInfo']}
      propertiesConfig={propertiesConfig}
      customPanels={[CommonPropertiesPanelWrapper]}
      callbacks={callbacks}
    />
  );

  if (!readOnly) {
    return commonProperties;
  }

  return (
    <div className={styles.readOnlyContainer}>
      <div className={styles.readOnlyContent}>{commonProperties}</div>
      <div className={styles.readOnlyFooter}>
        <Button
          kind="secondary"
          size="xl"
          className={styles.readOnlyCloseButton}
          onClick={handleClosePropertiesDialog}
        >
          {intl.formatMessage(messages.closeButton)}
        </Button>
      </div>
    </div>
  );
}

export default CommonPropertiesWrapper;
