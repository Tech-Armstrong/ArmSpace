// Icons from Phosphor (MIT): rounded, friendly line icons ("regular"). Small directional and action glyphs (arrows,
// close, check, plus) use the bold weight so they stay crisp; the section chips pass weight="duotone" for a soft fill. The wrapper span keeps the old sizing: CSS sets the
// span's width and height, and the svg fills it.
import {
  AirplaneTilt, ArrowClockwise, ArrowLeft, ArrowRight, CalendarDots, Check, Copy, DotsSixVertical, DownloadSimple,
  EnvelopeSimple, Eye, Folder, HouseSimple, List, LockSimple, MagnifyingGlass, MagnifyingGlassPlus, Moon, NotePencil,
  PaperPlaneTilt, Paperclip, PencilSimple, Plus, ShieldCheck, SidebarSimple, SlidersHorizontal, SquaresFour, Sun, Trash,
  Tray, TreeStructure, UserCircle, UsersThree, X, IdentificationCard, Buildings, GraduationCap, Laptop, Briefcase, Gift,
  BookOpen, Scroll, Door, CaretDown, Camera, Megaphone,
} from "@phosphor-icons/react/ssr";

const ICONS = {
  plus: [Plus, "bold"],
  send: [PaperPlaneTilt, "regular"],
  copy: [Copy, "regular"],
  note: [NotePencil, "regular"],
  x: [X, "bold"],
  check: [Check, "bold"],
  menu: [List, "bold"],
  sidebar: [SidebarSimple, "regular"],
  shield: [ShieldCheck, "regular"],
  arrow: [ArrowRight, "bold"],
  pencil: [PencilSimple, "regular"],
  clip: [Paperclip, "bold"],
  refresh: [ArrowClockwise, "bold"],
  folder: [Folder, "regular"],
  sun: [Sun, "regular"],
  moon: [Moon, "regular"],
  calendar: [CalendarDots, "regular"],
  grid: [SquaresFour, "regular"],
  grip: [DotsSixVertical, "bold"],
  trash: [Trash, "regular"],
  back: [ArrowLeft, "bold"],
  zoom: [MagnifyingGlassPlus, "regular"],
  flow: [TreeStructure, "regular"],
  mail: [EnvelopeSimple, "regular"],
  users: [UsersThree, "regular"],
  user: [UserCircle, "regular"],
  inbox: [Tray, "regular"],
  sliders: [SlidersHorizontal, "regular"],
  plane: [AirplaneTilt, "regular"],
  home: [HouseSimple, "regular"],
  lock: [LockSimple, "regular"],
  eye: [Eye, "regular"],
  download: [DownloadSimple, "bold"],
  search: [MagnifyingGlass, "bold"],
  id: [IdentificationCard, "regular"],
  buildings: [Buildings, "regular"],
  graduation: [GraduationCap, "regular"],
  laptop: [Laptop, "regular"],
  briefcase: [Briefcase, "regular"],
  gift: [Gift, "regular"],
  book: [BookOpen, "regular"],
  scroll: [Scroll, "regular"],
  door: [Door, "regular"],
  caret: [CaretDown, "bold"],
  camera: [Camera, "regular"],
  megaphone: [Megaphone, "regular"],
};

export default function Icon({ name, weight }) {
  const [Glyph, w] = ICONS[name] || [];
  return (
    <span className="icon" aria-hidden="true">
      {Glyph && <Glyph size="100%" weight={weight || w} />}
    </span>
  );
}
