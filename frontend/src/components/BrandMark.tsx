import React from "react";

interface Props {
  size?: number;
  variant?: "mark" | "lockup";
}

export function BrandMark({ size = 34, variant = "mark" }: Props) {
  const iconWidth = Math.round(size * (64 / 44));
  const iconHeight = size;

  const markSvg = (
    <svg
      width={iconWidth}
      height={iconHeight}
      viewBox="0 0 64 44"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-label="CarVault"
      style={{ display: "block", flexShrink: 0 }}
    >
      {/* Upper faceted C-bracket */}
      <path
        d="M2 23.5V15.2L17.5 1.5H46.5L62 14.5H27.5C21.5 14.5 15.5 18.2 10.2 21.3C7.2 23 4.5 23.5 2 23.5Z"
        fill="#D94E28"
      />
      {/* Aerodynamic fastback roofline swoop */}
      <path
        d="M11.5 23.2C18.5 18.6 26.8 16.6 35.5 17.1C43.2 17.5 50.8 20.2 58.5 23.2H11.5Z"
        fill="#D94E28"
      />
      {/* Lower faceted C-bracket */}
      <path
        d="M2 25.5C6.5 25.6 10.6 26.7 15.2 28.1C18.8 29.2 22.5 29.6 27.5 29.6H62L46.5 42.5H17.5L2 28.8V25.5Z"
        fill="#D94E28"
      />
    </svg>
  );

  if (variant === "mark") {
    return markSvg;
  }

  const fontSize = Math.round(size * 0.72);
  const subFontSize = Math.round(size * 0.56);

  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: Math.round(size * 0.34),
        lineHeight: 1,
        userSelect: "none",
      }}
    >
      {markSvg}
      <span
        style={{
          display: "inline-flex",
          alignItems: "baseline",
          gap: 5,
          color: "var(--ink)",
        }}
      >
        <span
          style={{
            fontSize,
            fontWeight: 700,
            letterSpacing: "-0.03em",
          }}
        >
          CarVault
        </span>
        <span
          style={{
            fontSize: subFontSize,
            fontWeight: 400,
            letterSpacing: "-0.01em",
            color: "var(--ink)",
          }}
        >
          India
        </span>
      </span>
    </span>
  );
}
