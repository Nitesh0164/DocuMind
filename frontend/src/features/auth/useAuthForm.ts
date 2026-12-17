import { useMutation } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { getFieldErrors, hasErrors, type FieldErrors, type FieldName } from './validation.ts'

interface AuthFormOptions<Name extends FieldName> {
  /** In the order in which the page shows the fields. */
  initialValues: Record<Name, string>
  validate: (values: Record<Name, string>) => FieldErrors
  onSubmit: (values: Record<Name, string>) => Promise<unknown>
}

/** What login and registration have in common: the input, its errors, the focus and sending. */
export function useAuthForm<Name extends FieldName>({
  initialValues,
  validate,
  onSubmit,
}: AuthFormOptions<Name>) {
  const [values, setValues] = useState(initialValues)
  const [errors, setErrors] = useState<FieldErrors>({})
  const inputs = useRef<Partial<Record<FieldName, HTMLInputElement | null>>>({})

  function showErrors(next: FieldErrors): void {
    setErrors(next)
    // Take the user to the first problem. The screen reader then reads the field and its error.
    const first = (Object.keys(initialValues) as Name[]).find((name) => next[name])
    if (first) inputs.current[first]?.focus()
  }

  const submission = useMutation({
    mutationFn: onSubmit,
    onError: (error) => showErrors(getFieldErrors(error)),
  })
  const isAboutOneField = hasErrors(getFieldErrors(submission.error))

  function handleSubmit(event: FormEvent): void {
    event.preventDefault() // the browser would reload the page
    if (submission.isPending) return // a double click must not send it twice
    submission.reset()
    const problems = validate(values)
    showErrors(problems)
    if (!hasErrors(problems)) submission.mutate(values)
  }

  /** Everything that connects one input with this form. */
  function getFieldProps(name: Name) {
    return {
      name,
      value: values[name],
      error: errors[name],
      onChange: (value: string) => setValues((current) => ({ ...current, [name]: value })),
      inputRef: (input: HTMLInputElement | null) => {
        inputs.current[name] = input
      },
    }
  }

  return {
    values,
    getFieldProps,
    /** For the form itself. The error is the one that belongs to no single field. */
    formProps: {
      onSubmit: handleSubmit,
      isPending: submission.isPending,
      error: isAboutOneField ? undefined : submission.error?.message,
    },
  }
}
