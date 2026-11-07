import { useState, type FormEvent } from 'react'
import '../Register.css'
import SmallBrandLogo from './SmallBrandLogo'
import { BackArrowIcon, GoogleIcon, VisibilityIcon } from './Login'

export type RegisterValues = {
  fullName: string
  email: string
  phone: string
  password: string
  confirmPassword: string
}

type FieldName = keyof RegisterValues
type RegisterErrors = Partial<Record<FieldName, string>>

type RegisterProps = {
  values: RegisterValues
  onValuesChange: (values: RegisterValues) => void
  onNext: () => void
  onBack: () => void
  onLogin: () => void
}

const fields: {
  name: FieldName
  label: string
  placeholder: string
  type: 'text' | 'email' | 'tel' | 'password'
  autoComplete: string
}[] = [
  { name: 'fullName', label: 'Họ và tên', placeholder: 'Nguyễn Văn A', type: 'text', autoComplete: 'name' },
  { name: 'email', label: 'Gmail', placeholder: 'Anguyen12321@gmail.com', type: 'email', autoComplete: 'email' },
  { name: 'phone', label: 'SĐT', placeholder: '090xxxxx88', type: 'tel', autoComplete: 'tel' },
  { name: 'password', label: 'Mật khẩu', placeholder: '********', type: 'password', autoComplete: 'new-password' },
  { name: 'confirmPassword', label: 'Xác nhận mật khẩu', placeholder: '********', type: 'password', autoComplete: 'new-password' },
]

function validate(values: RegisterValues): RegisterErrors {
  const errors: RegisterErrors = {}
  if (!values.fullName.trim()) errors.fullName = 'Vui lòng nhập họ và tên.'
  if (!values.email.trim()) errors.email = 'Vui lòng nhập Gmail.'
  else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(values.email.trim())) errors.email = 'Gmail không đúng định dạng.'

  const phone = values.phone.replace(/[\s.-]/g, '')
  if (!phone) errors.phone = 'Vui lòng nhập số điện thoại.'
  else if (!/^(?:0\d{9}|\+84\d{9})$/.test(phone)) errors.phone = 'Số điện thoại không đúng định dạng.'

  if (!values.password) errors.password = 'Vui lòng nhập mật khẩu.'
  if (!values.confirmPassword) errors.confirmPassword = 'Vui lòng xác nhận mật khẩu.'
  else if (values.confirmPassword !== values.password) errors.confirmPassword = 'Mật khẩu xác nhận không khớp.'
  return errors
}

function Register({ values, onValuesChange, onNext, onBack, onLogin }: RegisterProps) {
  const [errors, setErrors] = useState<RegisterErrors>({})
  const [visiblePasswords, setVisiblePasswords] = useState({ password: false, confirmPassword: false })
  const [feedback, setFeedback] = useState('')

  function updateField(name: FieldName, value: string) {
    onValuesChange({ ...values, [name]: value })
    setErrors((current) => ({ ...current, [name]: undefined }))
    setFeedback('')
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const nextErrors = validate(values)
    setErrors(nextErrors)
    if (Object.keys(nextErrors).length > 0) {
      setFeedback('Vui lòng kiểm tra lại thông tin đã nhập.')
      return
    }
    setFeedback('')
    onNext()
  }

  return (
    <main className="register" aria-label="Tạo tài khoản SafeNest">
      <header className="register__top">
        <button className="register__back" type="button" aria-label="Quay lại" onClick={onBack}>
          <BackArrowIcon />
        </button>
        <SmallBrandLogo className="register__logo" />
      </header>

      <div className="register__heading">
        <h1>Tạo tài khoản</h1>
        <p>Bắt đầu tìm trọ an toàn cùng SafeNest</p>
      </div>

      <form className="register__form" onSubmit={handleSubmit} noValidate>
        <div className="register__fields">
          {fields.map((field) => {
            const isPassword = field.name === 'password' || field.name === 'confirmPassword'
            const visible = field.name === 'password'
              ? visiblePasswords.password
              : field.name === 'confirmPassword' && visiblePasswords.confirmPassword
            const inputType = isPassword && visible ? 'text' : field.type
            const errorId = `register-${field.name}-error`

            return (
              <div className="register__field" key={field.name}>
                <label htmlFor={`register-${field.name}`}>{field.label}</label>
                <div className="register__input-wrap">
                  <input
                    id={`register-${field.name}`}
                    name={field.name}
                    type={inputType}
                    autoComplete={field.autoComplete}
                    inputMode={field.name === 'phone' ? 'tel' : undefined}
                    placeholder={field.placeholder}
                    value={values[field.name]}
                    onChange={(event) => updateField(field.name, event.target.value)}
                    aria-invalid={Boolean(errors[field.name])}
                    aria-describedby={errors[field.name] ? errorId : undefined}
                    required
                  />
                  {isPassword && (
                    <button
                      className="register__visibility"
                      type="button"
                      aria-label={`${visible ? 'Ẩn' : 'Hiện'} ${field.label.toLowerCase()}`}
                      aria-pressed={visible}
                      onClick={() => setVisiblePasswords((current) => ({ ...current, [field.name]: !visible }))}
                    >
                      <VisibilityIcon visible={visible} />
                    </button>
                  )}
                </div>
                {errors[field.name] && <span className="register__error" id={errorId}>{errors[field.name]}</span>}
              </div>
            )
          })}
        </div>
        <button className="register__submit" type="submit">Tiếp</button>
      </form>

      <div className="register__divider" aria-hidden="true"><span>hoặc</span></div>
      <button className="register__google" type="button" onClick={() => setFeedback('Đăng ký với Google hiện chưa khả dụng.')}>
        <GoogleIcon />
        Tiếp tục với Google
      </button>
      {feedback && <p className="register__feedback" role="status">{feedback}</p>}
      <footer className="register__footer">Đã có tài khoản? <button type="button" onClick={onLogin}>Đăng nhập</button></footer>
    </main>
  )
}

export default Register
