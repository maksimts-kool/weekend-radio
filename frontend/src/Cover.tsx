import { Box } from "@mantine/core";

/**
 * Album art from a YouTube thumbnail. YouTube serves 4:3 images with the 16:9 video
 * letterboxed inside, and square album art inside that, so we show only the centre square.
 */
export function Cover({ src, size, radius = "sm" }: { src?: string; size?: number | string; radius?: string }) {
  return (
    <Box
      role="presentation"
      w={size}
      h={size}
      style={{
        flex: "none",
        aspectRatio: "1",
        borderRadius: `var(--mantine-radius-${radius})`,
        backgroundColor: "var(--mantine-color-dark-5)",
        backgroundImage: src ? `url("${src}")` : undefined,
        backgroundRepeat: "no-repeat",
        backgroundPosition: "center",
        backgroundSize: "177.8% auto",
      }}
    />
  );
}
