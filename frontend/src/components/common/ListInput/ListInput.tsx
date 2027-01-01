import { useEffect, useRef, useState, type JSX, type KeyboardEvent } from 'react';
import { useIntl } from 'react-intl';
import {
  Button,
  IconButton,
  Pagination,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  TextInput,
} from '@carbon/react';
import { Add, SubtractAlt } from '@carbon/icons-react';
import { maskSensitiveJsonValues, redactUrlCredentials } from '@/utils/json';
import styles from './ListInput.module.scss';
import { messages } from './ListInput.messages';

const PAGE_SIZE = 5;

/**
 * Props for {@link ListInput}.
 */
interface ListInputProps {
  /** HTML `id` forwarded to the underlying `TextInput`. */
  id: string;
  /** Controlled list of committed items. */
  items: string[];
  /** Called with the updated array whenever an item is added or removed. */
  onChange: (items: string[]) => void;
  /** Accessible label for the text input (visually hidden). */
  labelText: string;
  /** Header text of the table listing the committed items. */
  tableTitle: string;
  /** Placeholder shown inside the text input when empty. */
  placeholder?: string;
  /** Helper text rendered below the input. */
  helperText?: string;
  /**
   * Optional pre-commit validator called with the candidate item and current
   * committed list. Returning a non-empty string prevents commit and displays
   * the message as the input's invalid state until edited.
   */
  validateItem?: (candidate: string, items: string[]) => string | null;
  /** Optional maximum number of committed items allowed. */
  maxItems?: number;
  /** Helper text shown instead of `helperText` when `items.length >= maxItems`. */
  maxItemsHelperText?: string;
  /**
   * When true (default), trims whitespace and trailing commas before commit.
   * Set to false to preserve raw text for strict pre-commit validation.
   */
  trimOnCommit?: boolean;
  /**
   * When true (default), pressing the comma key commits the pending text.
   * Set to false when items may legitimately contain commas.
   */
  commitOnComma?: boolean;
  /** When true, adding and removing items is disabled while table viewing and pagination remain interactive. */
  disabled?: boolean;
  /** When true, renders a read-only paginated table without input, Add, or row Remove controls (or "-" when empty). */
  readOnly?: boolean;
}

/**
 * Text input with an explicit **Add +** button and a table of committed items.
 *
 * Behaviour:
 * - Pending text is committed only on Enter, comma (unless `commitOnComma={false}`),
 *   or clicking **Add +**.
 * - Losing focus never commits or clears the pending text, so users can switch
 *   to another application (e.g. to copy a filename) and return to append.
 * - Optional `validateItem` runs before commit; returning a message keeps the
 *   text and flags the input invalid until edited.
 * - Adding a value that already exists is rejected: the text is kept and the
 *   input is flagged invalid with an explanatory message until it is edited.
 * - When `maxItems` is reached, entry and the Add button are disabled while
 *   row Remove buttons stay enabled so items can still be removed.
 * - Each row has a remove button; the table is paginated, and adding an item
 *   jumps to the page that contains it.
 */
export function ListInput({
  id,
  items,
  onChange,
  labelText,
  tableTitle,
  placeholder,
  helperText,
  validateItem,
  maxItems,
  maxItemsHelperText,
  trimOnCommit = true,
  commitOnComma = true,
  disabled = false,
  readOnly = false,
}: ListInputProps): JSX.Element {
  const intl = useIntl();
  const [inputValue, setInputValue] = useState('');
  const [duplicateValue, setDuplicateValue] = useState<string | null>(null);
  const [customError, setCustomError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const tableWrapperRef = useRef<HTMLDivElement>(null);

  const isAtCapacity = maxItems !== undefined && items.length >= maxItems;
  const wasAtCapacityRef = useRef(isAtCapacity);

  // When adding the final allowed item disables the input, move focus to the
  // first visible Remove button so keyboard users do not lose focus to body.
  useEffect(() => {
    if (!readOnly && !disabled && !wasAtCapacityRef.current && isAtCapacity) {
      const firstRemoveBtn =
        tableWrapperRef.current?.querySelector<HTMLButtonElement>('tbody button');
      firstRemoveBtn?.focus();
    }
    wasAtCapacityRef.current = isAtCapacity;
  }, [readOnly, disabled, isAtCapacity]);

  const pageCount = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const pageStart = (currentPage - 1) * PAGE_SIZE;
  const pageItems = items.slice(pageStart, currentPage * PAGE_SIZE);

  const commit = (): void => {
    if (disabled || isAtCapacity) {
      return;
    }

    const candidate = trimOnCommit
      ? inputValue.trim().replace(/,+$/, '').trim()
      : inputValue;

    if (!candidate || (!validateItem && !candidate.trim())) {
      setInputValue('');
      return;
    }

    if (validateItem) {
      const errorMessage = validateItem(candidate, items);
      if (errorMessage) {
        setCustomError(errorMessage);
        setDuplicateValue(null);
        return;
      }
    }

    if (items.includes(candidate)) {
      setDuplicateValue(candidate);
      setCustomError(null);
      return;
    }

    onChange([...items, candidate]);
    // Show the page that contains the newly added item
    setPage(Math.ceil((items.length + 1) / PAGE_SIZE));
    setInputValue('');
    setCustomError(null);
    setDuplicateValue(null);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>): void => {
    if (e.key === 'Enter' || (commitOnComma && e.key === ',')) {
      e.preventDefault();
      commit();
    }
  };

  const handleRemove = (indexToRemove: number): void => {
    onChange(items.filter((_, idx) => idx !== indexToRemove));
  };

  const activeError =
    customError ??
    (duplicateValue !== null
      ? intl.formatMessage(messages.duplicateValue, { value: duplicateValue })
      : undefined);

  const effectiveHelperText =
    isAtCapacity && maxItemsHelperText ? maxItemsHelperText : helperText;

  if (readOnly) {
    if (items.length === 0) {
      return (
        <div id={id} className={styles.readOnlyEmpty} data-readonly-value="empty">
          -
        </div>
      );
    }
    return (
      <div id={id} className={styles.wrapper} data-readonly-value="list">
        <div className={styles.readOnlyTableWrapper} ref={tableWrapperRef}>
          <Table size="lg" aria-label={tableTitle}>
            <TableHead>
              <TableRow>
                <TableHeader>{tableTitle}</TableHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {pageItems.map((item, idx) => {
                const absoluteIndex = pageStart + idx;
                const displayValue =
                  typeof item === 'string'
                    ? redactUrlCredentials(item)
                    : (JSON.stringify(maskSensitiveJsonValues(item)) ?? String(item));
                return (
                  <TableRow key={`${absoluteIndex}-${displayValue}`}>
                    <TableCell className={styles.valueCell}>{displayValue}</TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>

          {pageCount > 1 && (
            <Pagination
              page={currentPage}
              pageSize={PAGE_SIZE}
              pageSizes={[PAGE_SIZE]}
              totalItems={items.length}
              itemsPerPageText={intl.formatMessage(messages.itemsPerPage)}
              backwardText={intl.formatMessage(messages.previousPage)}
              forwardText={intl.formatMessage(messages.nextPage)}
              itemRangeText={(min: number, max: number, total: number) =>
                intl.formatMessage(messages.itemRange, { min, max, total })}
              pageRangeText={(current: number, total: number) =>
                intl.formatMessage(messages.pageRange, { current, total })}
              onChange={({ page: p }) => { setPage(p); }}
            />
          )}
        </div>
      </div>
    );
  }

  return (
    <div className={styles.wrapper}>
      <div className={styles.inputRow}>
        <div className={styles.inputCell}>
          <TextInput
            id={id}
            labelText={labelText}
            hideLabel
            placeholder={placeholder}
            value={inputValue}
            disabled={disabled || isAtCapacity}
            onChange={(e) => {
              setInputValue(e.target.value);
              setDuplicateValue(null);
              setCustomError(null);
            }}
            onKeyDown={handleKeyDown}
            helperText={effectiveHelperText}
            invalid={!isAtCapacity && activeError !== undefined}
            invalidText={!isAtCapacity ? activeError : undefined}
          />
        </div>

        <Button
          kind="tertiary"
          size="md"
          renderIcon={Add}
          className={styles.addButton}
          disabled={disabled || isAtCapacity || !inputValue.trim()}
          onClick={commit}
        >
          {intl.formatMessage(messages.addButton)}
        </Button>
      </div>

      {items.length > 0 && (
        <div className={styles.tableWrapper} ref={tableWrapperRef}>
          <Table size="lg" aria-label={tableTitle}>
            <TableHead>
              <TableRow>
                <TableHeader colSpan={2}>{tableTitle}</TableHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {pageItems.map((item, idx) => {
                const absoluteIndex = pageStart + idx;
                const displayValue =
                  typeof item === 'string' ? item : (JSON.stringify(item) ?? String(item));
                return (
                  <TableRow key={`${absoluteIndex}-${displayValue}`}>
                    <TableCell className={styles.valueCell}>{displayValue}</TableCell>
                    <TableCell className={styles.removeCell}>
                      <IconButton
                        kind="ghost"
                        size="sm"
                        disabled={disabled}
                        label={intl.formatMessage(messages.removeItem)}
                        onClick={() => { handleRemove(absoluteIndex); }}
                      >
                        <SubtractAlt />
                      </IconButton>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>

          {pageCount > 1 && (
            <Pagination
              page={currentPage}
              pageSize={PAGE_SIZE}
              pageSizes={[PAGE_SIZE]}
              totalItems={items.length}
              itemsPerPageText={intl.formatMessage(messages.itemsPerPage)}
              backwardText={intl.formatMessage(messages.previousPage)}
              forwardText={intl.formatMessage(messages.nextPage)}
              itemRangeText={(min: number, max: number, total: number) =>
                intl.formatMessage(messages.itemRange, { min, max, total })}
              pageRangeText={(current: number, total: number) =>
                intl.formatMessage(messages.pageRange, { current, total })}
              onChange={({ page: p }) => { setPage(p); }}
            />
          )}
        </div>
      )}
    </div>
  );
}
