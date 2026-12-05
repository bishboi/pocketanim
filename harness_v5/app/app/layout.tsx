import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = { title: "harness v5", description: "Free-form Manim, written in one pass, compared across models" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
