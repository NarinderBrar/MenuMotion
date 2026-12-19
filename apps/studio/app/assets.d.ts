// Vite turns imported images into URLs (e.g. the Studio logo in StudioNav.tsx).
declare module "*.png" {
  const url: string;
  export default url;
}
