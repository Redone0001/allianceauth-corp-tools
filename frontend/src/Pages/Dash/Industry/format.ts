export const utcTime = (date: string) =>
  new Date(date).toISOString().slice(0, 16).replace("T", " ");
