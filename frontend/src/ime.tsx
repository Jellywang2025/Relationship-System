import { useRef, useState, type ChangeEvent, type ComponentPropsWithoutRef, type CompositionEvent } from "react";

type TextField = HTMLInputElement | HTMLTextAreaElement;
type TextProps<Tag extends "input" | "textarea"> = Omit<ComponentPropsWithoutRef<Tag>, "value" | "defaultValue" |
  "onChange" | "onCompositionStart" | "onCompositionEnd"> & {
  value: string;
  onValueChange: (value: string) => void;
};

function useImeText<T extends TextField>(value: string, onValueChange: (value: string) => void) {
  const [preedit, setPreedit] = useState<string | null>(null);
  const composing = useRef(false);

  return {
    value: preedit ?? value,
    onCompositionStart(event: CompositionEvent<T>) {
      composing.current = true;
      setPreedit(event.currentTarget.value);
    },
    onChange(event: ChangeEvent<T>) {
      const text = event.currentTarget.value;
      if (composing.current) setPreedit(text);
      else if (text !== value) onValueChange(text);
    },
    onCompositionEnd(event: CompositionEvent<T>) {
      composing.current = false;
      setPreedit(null);
      const text = event.currentTarget.value;
      if (text !== value) onValueChange(text);
    },
  };
}

export function ImeInput({ value, onValueChange, ...props }: TextProps<"input">) {
  const text = useImeText<HTMLInputElement>(value, onValueChange);
  return <input {...props} {...text} />;
}

export function ImeTextarea({ value, onValueChange, ...props }: TextProps<"textarea">) {
  const text = useImeText<HTMLTextAreaElement>(value, onValueChange);
  return <textarea {...props} {...text} />;
}

export function isImeKey(event: KeyboardEvent) {
  return event.isComposing || event.keyCode === 229;
}

export function ImeForm(props: Omit<ComponentPropsWithoutRef<"form">,
  "onCompositionStart" | "onCompositionEnd" | "onKeyDown" | "onSubmitCapture">) {
  const composingField = useRef<EventTarget | null>(null);
  const candidateEnter = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  return <form {...props} onCompositionStart={(event) => { composingField.current = event.target; }}
    onCompositionEnd={() => { composingField.current = null; }}
    onKeyDown={(event) => {
      if (candidateEnter.current !== undefined) clearTimeout(candidateEnter.current);
      candidateEnter.current = undefined;
      if (!isImeKey(event.nativeEvent) && composingField.current !== event.target) return;

      // 保留浏览器的候选键行为，只阻止页面快捷键及其可能触发的隐式提交。
      event.stopPropagation();
      if (event.key === "Enter" || event.code === "Enter" || event.code === "NumpadEnter") {
        candidateEnter.current = setTimeout(() => { candidateEnter.current = undefined; });
      }
    }}
    onSubmitCapture={(event) => {
      const stillComposing = composingField.current !== null && composingField.current === document.activeElement;
      if (candidateEnter.current === undefined && !stillComposing) return;
      event.preventDefault();
      event.stopPropagation();
    }} />;
}
