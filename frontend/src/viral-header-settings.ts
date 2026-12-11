export type ViralHeaderSettings = {
  identity_group_x: number;
  identity_group_y: number;
  logo_x: number;
  logo_y: number;
  logo_diameter: number;
  logo_border: number;
  identity_gap: number;
  name_x: number;
  name_y: number;
  name_size: number;
  headline_x: number;
  headline_y: number;
  headline_size: number;
  headline_weight: number;
  headline_letter_spacing: number;
  headline_line_height: number;
  headline_max_width: number;
  header_height: number;
  background_mode: 'solid' | 'video_dark';
  background_opacity: number;
  font_family: 'arial' | 'inter' | 'montserrat';
  headline_color: string;
};

export const VIRAL_HEADER_DEFAULTS: ViralHeaderSettings = {
  identity_group_x: 0,
  identity_group_y: 0,
  logo_x: 0,
  logo_y: 183,
  logo_diameter: 190,
  logo_border: 4,
  identity_gap: 14,
  name_x: 0,
  name_y: 0,
  name_size: 60,
  headline_x: 0,
  headline_y: 434,
  headline_size: 55,
  headline_weight: 700,
  headline_letter_spacing: -0.5,
  headline_line_height: 1.25,
  headline_max_width: 990,
  header_height: 602,
  background_mode: 'solid',
  background_opacity: 92,
  font_family: 'arial',
  headline_color: '#ffffff',
};

export function defaultViralHeaderSettings(): ViralHeaderSettings {
  return {...VIRAL_HEADER_DEFAULTS};
}
