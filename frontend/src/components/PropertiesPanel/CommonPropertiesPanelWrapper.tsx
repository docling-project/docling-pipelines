/**
 * CommonPropertiesPanelWrapper - Class-based wrapper for Elyra's customPanels
 * This wrapper is required by Elyra's CommonProperties component to render custom panels
 */

import type React from 'react';
import { Provider } from 'react-redux';
import { store } from '@/store';
import type { ElyraController } from '@/types';
import { CommonPropertiesPanel } from './CommonPropertiesPanel';

/**
 * Wrapper class for CommonPropertiesPanel
 * Elyra's customPanels expects a class with specific methods
 */
class CommonPropertiesPanelWrapper {
  private parameters: unknown;
  private controller: ElyraController;
  private data: unknown;

  /**
   * Static ID method required by Elyra
   * This ID is referenced in paramDef JSON files
   */
  static id(): string {
    return 'common_properties_panel';
  }

  /**
   * Constructor receives parameters from Elyra
   */
  constructor(parameters: unknown, controller: ElyraController, data: unknown) {
    this.parameters = parameters;
    this.controller = controller;
    this.data = data;
  }

  /**
   * Render method called by Elyra to display the panel
   */
  renderPanel(): React.ReactElement {
    // Elyra's CommonProperties renders its panels inside another internal Redux Provider, which
    // shadows our application-level Redux context again. This nested Provider restores access to our
    // existing application store within the custom panel subtree.
    return (
      <Provider store={store}>
        <CommonPropertiesPanel
          parameters={this.parameters}
          controller={this.controller}
          data={this.data}
        />
      </Provider>
    );
  }
}

export default CommonPropertiesPanelWrapper;
