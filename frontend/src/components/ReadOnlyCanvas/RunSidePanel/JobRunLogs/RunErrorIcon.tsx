import type { JSX } from 'react';

interface RunErrorIconProps {
  size?: number | string;
  className?: string;
  'aria-hidden'?: boolean | 'true' | 'false';
}

/**
 * Run error icon from the design (a bug under a spotlight cone). Carbon has no icon with this drawing.
 * Line art that follows the text color through currentColor.
 */
export function RunErrorIcon({
  size = 18,
  className,
  'aria-hidden': ariaHidden = 'true',
}: RunErrorIconProps): JSX.Element {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden={ariaHidden}
      focusable="false"
    >
      {/* Spotlight cone */}
      <path
        d="M11 2V14"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        fill="none"
      />
      <path
        d="M11 2L30 11L17 15"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        fill="none"
      />

      {/* Bug body */}
      <ellipse
        cx="11"
        cy="22.5"
        rx="4.5"
        ry="5.5"
        stroke="currentColor"
        strokeWidth="2"
        fill="none"
      />

      {/* Bug legs */}
      <path
        d="M2 18L6.5 20.5"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        fill="none"
      />
      <path
        d="M15.5 20.5L20 18"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        fill="none"
      />
      <path
        d="M1.5 22.5H6.5"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        fill="none"
      />
      <path
        d="M15.5 22.5H20.5"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        fill="none"
      />
      <path
        d="M2 27L6.5 24.5"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        fill="none"
      />
      <path
        d="M15.5 24.5L20 27"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        fill="none"
      />
    </svg>
  );
}
