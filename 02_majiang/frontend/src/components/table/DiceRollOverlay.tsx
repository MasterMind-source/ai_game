import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { audioManager } from "../../services/audioManager";

interface DiceRollOverlayProps {
  visible: boolean;
  dice: [number, number];
  dealerName: string;
  openSeatLabel: string;
  openStack: number;
  onComplete: () => void;
}

/** Traditional Chinese Mahjong ivory die (1 and 4 pips are cinnabar red, others deep ink). */
const DieFace: React.FC<{ value: number; rolling: boolean }> = ({ value, rolling }) => {
  const isRed = value === 1 || value === 4;
  const pipColor = isRed ? "#c81e1e" : "#1c140e";
  const pipPositions: Record<number, Array<[number, number]>> = {
    1: [[50, 50]],
    2: [
      [28, 28],
      [72, 72],
    ],
    3: [
      [26, 26],
      [50, 50],
      [74, 74],
    ],
    4: [
      [28, 28],
      [72, 28],
      [28, 72],
      [72, 72],
    ],
    5: [
      [26, 26],
      [74, 26],
      [50, 50],
      [26, 74],
      [74, 74],
    ],
    6: [
      [28, 24],
      [72, 24],
      [28, 50],
      [72, 50],
      [28, 76],
      [72, 76],
    ],
  };

  const pips = pipPositions[value] ?? pipPositions[1];
  const r = value === 1 ? 15 : 9.5;

  return (
    <div
      className={`relative h-16 w-16 sm:h-20 sm:w-20 rounded-[6px] border-2 border-[#cbb68c] bg-gradient-to-br from-[#fffdf7] via-[#f6ebd4] to-[#dfcda8] shadow-[0_6px_0_#9b8765,0_12px_24px_rgba(0,0,0,0.65)] flex items-center justify-center ${
        rolling ? "blur-[0.4px]" : ""
      }`}
    >
      <svg viewBox="0 0 100 100" className="h-full w-full p-1">
        {pips.map(([cx, cy], idx) => (
          <circle
            key={idx}
            cx={cx}
            cy={cy}
            r={r}
            fill={pipColor}
          />
        ))}
      </svg>
    </div>
  );
};

export const DiceRollOverlay: React.FC<DiceRollOverlayProps> = ({
  visible,
  dice,
  dealerName,
  openSeatLabel,
  openStack,
  onComplete,
}) => {
  const [rolling, setRolling] = useState(true);
  const [displayDice, setDisplayDice] = useState<[number, number]>([1, 6]);

  useEffect(() => {
    if (!visible) return;
    setRolling(true);
    audioManager.playDiceRoll();

    const rollInterval = window.setInterval(() => {
      setDisplayDice([
        1 + Math.floor(Math.random() * 6),
        1 + Math.floor(Math.random() * 6),
      ]);
    }, 75);

    const settleTimer = window.setTimeout(() => {
      window.clearInterval(rollInterval);
      setDisplayDice(dice);
      setRolling(false);
      audioManager.playTileClick(0.95);
    }, 950);

    const finishTimer = window.setTimeout(() => {
      onComplete();
    }, 2250);

    return () => {
      window.clearInterval(rollInterval);
      window.clearTimeout(settleTimer);
      window.clearTimeout(finishTimer);
    };
  }, [visible, dice, onComplete]);

  const total = dice[0] + dice[1];

  return (
    <AnimatePresence>
      {visible && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.22 }}
          onClick={onComplete}
          className="absolute inset-0 z-40 flex items-center justify-center bg-[#1e2d24]/35 backdrop-blur-[2px] cursor-pointer"
        >
          <motion.div
            initial={{ scale: 0.88, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.94, opacity: 0 }}
            transition={{ duration: 0.22 }}
            className="gilt-panel flex flex-col items-center gap-4 rounded-[6px] px-8 py-6 text-center shadow-[0_20px_50px_rgba(32,24,14,0.28)]"
          >
            <div className="text-sm font-black tracking-[0.25em] text-[#9a6318]">
              {rolling ? `庄家 ${dealerName} 掷骰开门…` : `掷骰定门 · 开牌`}
            </div>

            <div className="flex items-center gap-6 py-1">
              <motion.div
                animate={
                  rolling
                    ? {
                        rotate: [0, 140, 290, 460, 620, 720],
                        x: [-14, 10, -8, 6, 0],
                        y: [-16, 6, -10, 4, 0],
                      }
                    : { rotate: 0, x: 0, y: 0 }
                }
                transition={
                  rolling
                    ? { duration: 0.92, ease: "easeOut" }
                    : { type: "spring", stiffness: 380, damping: 20 }
                }
              >
                <DieFace value={displayDice[0]} rolling={rolling} />
              </motion.div>

              <motion.div
                animate={
                  rolling
                    ? {
                        rotate: [0, -160, -340, -520, -720],
                        x: [14, -10, 8, -4, 0],
                        y: [-12, 8, -8, 2, 0],
                      }
                    : { rotate: 0, x: 0, y: 0 }
                }
                transition={
                  rolling
                    ? { duration: 0.92, ease: "easeOut" }
                    : { type: "spring", stiffness: 380, damping: 20 }
                }
              >
                <DieFace value={displayDice[1]} rolling={rolling} />
              </motion.div>
            </div>

            <div className="min-h-[48px] flex flex-col items-center justify-center">
              {rolling ? (
                <div className="text-sm font-black tracking-widest text-[#1b6e4e] animate-pulse">
                  骰落有声，洗牌开局中…
                </div>
              ) : (
                <>
                  <div className="text-xl font-black tracking-wider text-[#2a1f14]">
                    {dice[0]} + {dice[1]} ={" "}
                    <span className="text-[#c82323]">{total} 点</span>
                  </div>
                  <div className="mt-1 text-sm font-extrabold text-[#5c4934]">
                    {openSeatLabel}开门 · 留 <span className="font-mono font-black text-[#1b6e4e]">{openStack}</span> 墩起抓
                  </div>
                </>
              )}
            </div>

            <div className="text-xs font-semibold text-[#826c50]">点击任意处可立即跳过</div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
