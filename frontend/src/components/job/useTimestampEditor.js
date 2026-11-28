import { useCallback, useRef, useState } from "react";
import { formatTimePrecise, parseTimestamp } from "../../utils/time";

/** Inline "click to type a timestamp" editing for the IN/OUT cards. */
export default function useTimestampEditor({ setTimestampToValue }) {
  const [editingField, setEditingField] = useState(null);
  const [tsInputValue, setTsInputValue] = useState("");
  const [tsInputError, setTsInputError] = useState(false);
  const tsInputRef = useRef(null);

  const startTsEdit = useCallback((field, value) => {
    setEditingField(field);
    setTsInputValue(formatTimePrecise(value));
    setTsInputError(false);
    setTimeout(() => tsInputRef.current?.select(), 0);
  }, []);

  const commitTsEdit = useCallback(() => {
    if (!editingField) return;
    const parsed = parseTimestamp(tsInputValue);
    if (parsed === null) {
      setTsInputError(true);
    } else {
      setTimestampToValue(editingField, parsed);
      setEditingField(null);
      setTsInputError(false);
    }
  }, [editingField, tsInputValue, setTimestampToValue]);

  const cancelTsEdit = useCallback(() => {
    setEditingField(null);
    setTsInputError(false);
  }, []);

  const handleInputChange = useCallback((value) => {
    setTsInputValue(value);
    setTsInputError(false);
  }, []);

  return {
    editingField,
    tsInputValue,
    tsInputError,
    tsInputRef,
    setEditingField,
    startTsEdit,
    commitTsEdit,
    cancelTsEdit,
    handleInputChange,
  };
}
